from datetime import date, datetime, timedelta
import logging
import re

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python < 3.9 fallback
    ZoneInfo = None

from odoo import fields, http
from odoo.exceptions import UserError, ValidationError
from odoo.http import request

_logger = logging.getLogger(__name__)

# Clinic configuration (Ahmedabad, IST)
CLINIC_INFO = {
    'name': 'PashuMitra',
    'branch': 'PashuMitra Ahmedabad',
    'tagline': 'Compassionate Veterinary Care, Grooming & Boarding in Ahmedabad',
    'city': 'Ahmedabad',
    'state': 'Gujarat',
    'country': 'India',
    'address': 'SG Highway, Bodakdev, Ahmedabad, Gujarat 380054',
    'phone': '+91 79 4000 1234',
    'email': 'care@pashumitra.in',
    'hours_display': '9 AM – 8 PM',
    'hours_detail': 'Open Daily: 9:00 AM – 8:00 PM IST',
    'open_hour': 9,
    'close_hour': 20,
    'slot_duration_minutes': 60,
    'currency_symbol': '₹',
}

EMAIL_RE = re.compile(r'^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$')
DUE_SOON_DAYS = 30
CANCELLED_STATES = frozenset({'cancel', 'cancelled', 'canceled', 'rejected', 'no_show'})


def _clinic_today():
    """Return today's date in Ahmedabad local time (Asia/Kolkata)."""
    if ZoneInfo is not None:
        return datetime.now(ZoneInfo('Asia/Kolkata')).date()
    return fields.Date.context_today(request.env.user)


def _format_inr(amount):
    """Format a numeric amount using Indian digit grouping with the ₹ symbol."""
    if amount is None or amount is False:
        return '₹0'
    try:
        num = float(amount)
    except (TypeError, ValueError):
        return '₹0'

    sign = '-' if num < 0 else ''
    num = abs(num)
    if num.is_integer():
        integer_part = str(int(num))
        decimal_part = ''
    else:
        integer_part, decimal_part = f'{num:.2f}'.split('.')
        decimal_part = f'.{decimal_part}'

    if len(integer_part) > 3:
        last_three = integer_part[-3:]
        rest = integer_part[:-3]
        groups = []
        while len(rest) > 2:
            groups.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.insert(0, rest)
        formatted = ','.join(groups) + ',' + last_three
    else:
        formatted = integer_part

    return f'{sign}₹{formatted}{decimal_part}'


def _parse_int(value):
    """Safely parse a positive integer ID from form/query parameters."""
    if value in (None, False, ''):
        return None
    try:
        parsed = int(str(value).strip())
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None


def _parse_date(value):
    """Parse YYYY-MM-DD into a ``date`` object, or return ``None``."""
    if not value:
        return None
    raw = str(value).strip()
    try:
        return datetime.strptime(raw, '%Y-%m-%d').date()
    except ValueError:
        return None


def _generate_clinic_slots(open_hour=9, close_hour=20):
    """Generate 1-hour clinic slots from 09:00 through 19:00–20:00."""
    slots = []
    for hour in range(open_hour, close_hour):
        start_24 = f'{hour:02d}:00'
        end_24 = f'{hour + 1:02d}:00'
        start_dt = datetime.strptime(start_24, '%H:%M')
        end_dt = datetime.strptime(end_24, '%H:%M')
        label = f"{start_dt.strftime('%I:%M %p').lstrip('0')} – {end_dt.strftime('%I:%M %p').lstrip('0')}"
        slots.append({
            'code': start_24,
            'start': start_24,
            'end': end_24,
            'label': label,
        })
    return slots


def _normalize_slot_code(raw_slot):
    """Normalize slot representations ('09:00', '9:00 AM', 9.0, etc.) to 'HH:MM'."""
    if raw_slot in (None, False, ''):
        return None

    # Handle Odoo Float time fields (e.g. 9.5 -> 09:30, 14.0 -> 14:00)
    if isinstance(raw_slot, (int, float)) and not isinstance(raw_slot, bool):
        hour = int(raw_slot)
        minute = int(round((raw_slot - hour) * 60))
        if minute == 60:
            hour += 1
            minute = 0
        if 0 <= hour < 24 and 0 <= minute < 60:
            return f'{hour:02d}:{minute:02d}'
        return None

    text = str(raw_slot).strip()
    if not text:
        return None

    # Handle range strings like "09:00 – 10:00" or "09:00 - 10:00"
    for sep in ('–', '—', '-'):
        if sep in text:
            text = text.split(sep, 1)[0].strip()
            break

    # Handle datetime strings like "2027-01-02 10:00:00"
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%H:%M:%S', '%H:%M', '%I:%M %p', '%I %p'):
        try:
            dt = datetime.strptime(text.upper(), fmt)
            return f'{dt.hour:02d}:{dt.minute:02d}'
        except ValueError:
            continue

    return None


def _get_field_value(record, candidates, default=False):
    """Return the first existing non-empty field value from ``candidates``."""
    model_fields = record._fields
    for field_name in candidates:
        if field_name in model_fields:
            value = record[field_name]
            if value not in (None, False, ''):
                return value
    return default


def _has_model(model_name):
    """Return True if ``model_name`` is registered in the current Odoo registry."""
    return model_name in request.env.registry


def _compute_age_label(pet):
    """Compute a human-readable age string from ``dob`` or ``age`` fields."""
    dob = _get_field_value(pet, ('date_of_birth', 'dob', 'birth_date', 'birthdate'))
    if dob:
        if isinstance(dob, datetime):
            dob = dob.date()
        elif isinstance(dob, str):
            dob = _parse_date(dob)
        if isinstance(dob, date):
            today = _clinic_today()
            if dob <= today:
                months = (today.year - dob.year) * 12 + (today.month - dob.month)
                if today.day < dob.day:
                    months -= 1
                months = max(months, 0)
                years, rem_months = divmod(months, 12)
                if years and rem_months:
                    y_lbl = 'yr' if years == 1 else 'yrs'
                    m_lbl = 'mo' if rem_months == 1 else 'mos'
                    return f'{years} {y_lbl} {rem_months} {m_lbl}'
                if years:
                    y_lbl = 'year' if years == 1 else 'years'
                    return f'{years} {y_lbl}'
                m_lbl = 'month' if rem_months == 1 else 'months'
                return f'{rem_months} {m_lbl}'

    raw_age = _get_field_value(pet, ('age_display', 'age_text', 'age'))
    if raw_age not in (None, False, ''):
        if isinstance(raw_age, (int, float)) and not isinstance(raw_age, bool):
            age_num = int(raw_age) if float(raw_age).is_integer() else round(float(raw_age), 1)
            unit = 'year' if age_num == 1 else 'years'
            return f'{age_num} {unit}'
        return str(raw_age)

    return 'Not recorded'


def _vaccination_status(next_due_date, today):
    """Classify a vaccination as Overdue, Due Soon, or Up to Date."""
    if next_due_date:
        if isinstance(next_due_date, datetime):
            next_due_date = next_due_date.date()
        elif isinstance(next_due_date, str):
            next_due_date = _parse_date(next_due_date)

    if isinstance(next_due_date, date):
        if next_due_date < today:
            return {
                'code': 'overdue',
                'label': 'Overdue',
                'badge_class': 'bg-danger text-white',
            }
        if next_due_date <= today + timedelta(days=DUE_SOON_DAYS):
            return {
                'code': 'due_soon',
                'label': 'Due Soon',
                'badge_class': 'bg-warning text-dark',
            }

    return {
        'code': 'up_to_date',
        'label': 'Up to Date',
        'badge_class': 'bg-success text-white',
    }


def _is_senior_staff(staff):
    """Detect whether a staff record represents a Senior groomer/practitioner."""
    for flag in ('is_senior', 'is_senior_groomer', 'senior'):
        if flag in staff._fields and bool(staff[flag]):
            return True

    text_parts = []
    for attr in ('seniority', 'level', 'experience_level', 'job_title', 'role', 'designation', 'title'):
        if attr in staff._fields and staff[attr]:
            text_parts.append(str(staff[attr]).lower())
    combined = ' '.join(text_parts)
    return any(keyword in combined for keyword in ('senior', 'sr.', 'sr ', 'lead', 'master'))


def _format_staff_list(staff_records):
    """Normalize staff records with explicit Senior Groomer badges."""
    items = []
    for member in staff_records:
        is_senior = _is_senior_staff(member)
        role = _get_field_value(member, ('role', 'job_title', 'designation', 'staff_type'), default='Staff')
        role_str = str(role)
        # Preserve human-readable label if selection stores lowercase key
        if role_str.lower() in ('groomer', 'vet', 'veterinarian', 'doctor', 'caretaker', 'assistant'):
            role_label = role_str.replace('_', ' ').title()
        else:
            role_label = role_str

        is_groomer = 'groom' in role_label.lower()
        if is_senior and is_groomer and 'senior' not in role_label.lower():
            badge_label = 'Senior Groomer'
        elif is_senior:
            badge_label = f'Senior {role_label}' if 'senior' not in role_label.lower() else role_label
        else:
            badge_label = role_label

        items.append({
            'id': member.id,
            'name': member.name,
            'role': role_label,
            'is_groomer': is_groomer,
            'is_senior': is_senior,
            'badge_label': badge_label,
            'specialization': _get_field_value(member, ('specialization', 'specialty', 'skills'), default=''),
            'experience_years': _get_field_value(member, ('experience_years', 'years_experience'), default=0),
            'record': member,
        })
    return items


class PashuMitraWebsiteController(http.Controller):
    """Public website routes for PashuMitra Ahmedabad."""

    # ------------------------------------------------------------------
    # Shared helpers
    # ------------------------------------------------------------------

    def _get_services(self):
        """Fetch active pm.service records formatted with INR pricing."""
        if not _has_model('pm.service'):
            return request.env['ir.model'].browse(), []

        Service = request.env['pm.service'].sudo()
        domain = [('active', '=', True)] if 'active' in Service._fields else []
        order = 'sequence, name' if 'sequence' in Service._fields else 'name'
        records = Service.search(domain, order=order)

        cards = []
        for svc in records:
            price = _get_field_value(svc, ('price', 'price_inr', 'list_price', 'amount', 'fee'), default=0)
            duration = _get_field_value(svc, ('duration', 'duration_minutes', 'duration_hours'), default=0)
            cards.append({
                'id': svc.id,
                'name': svc.name,
                'category': _get_field_value(svc, ('category', 'service_type', 'type'), default='Care'),
                'description': _get_field_value(svc, ('description', 'short_description', 'notes'), default=''),
                'price': price,
                'price_inr': _format_inr(price),
                'duration': duration,
                'record': svc,
            })
        return records, cards

    def _get_staff(self):
        if not _has_model('pm.staff'):
            return []
        Staff = request.env['pm.staff'].sudo()
        domain = [('active', '=', True)] if 'active' in Staff._fields else []
        records = Staff.search(domain, order='name')
        return _format_staff_list(records)

    def _get_rooms(self):
        if not _has_model('pm.room'):
            return []
        Room = request.env['pm.room'].sudo()
        domain = [('active', '=', True)] if 'active' in Room._fields else []
        records = Room.search(domain, order='name')
        rooms = []
        for room in records:
            status = _get_field_value(room, ('status', 'state', 'availability_status'), default='available')
            rooms.append({
                'id': room.id,
                'name': room.name,
                'room_type': _get_field_value(room, ('room_type', 'type', 'category'), default='Consultation'),
                'status': str(status),
                'is_available': str(status).lower() in ('available', 'free', 'open', 'ready'),
                'capacity': _get_field_value(room, ('capacity',), default=1),
                'record': room,
            })
        return rooms

    def _get_kennels(self):
        if not _has_model('pm.kennel'):
            return []
        Kennel = request.env['pm.kennel'].sudo()
        domain = [('active', '=', True)] if 'active' in Kennel._fields else []
        records = Kennel.search(domain, order='name')
        kennels = []
        for kennel in records:
            status = _get_field_value(kennel, ('status', 'state', 'availability_status'), default='available')
            if 'is_occupied' in kennel._fields and kennel.is_occupied:
                status = 'occupied'
            rate = _get_field_value(kennel, ('daily_rate', 'rate_per_day', 'price_per_day', 'price'), default=0)
            kennels.append({
                'id': kennel.id,
                'name': kennel.name,
                'size': _get_field_value(kennel, ('size', 'kennel_size', 'category'), default='Standard'),
                'status': str(status),
                'is_available': str(status).lower() in ('available', 'free', 'open', 'vacant'),
                'rate_inr': _format_inr(rate) if rate else '',
                'record': kennel,
            })
        return kennels

    def _collect_booked_slots(self, target_date):
        """Return a dict mapping slot_code ('HH:MM') -> list of booking labels for ``target_date``."""
        booked = {}
        date_str = target_date.strftime('%Y-%m-%d')

        def _record_booking(slot_raw, label):
            code = _normalize_slot_code(slot_raw)
            if code:
                booked.setdefault(code, []).append(label)

        # 1. Check dedicated appointment/booking model if installed
        for model_name in ('pm.appointment', 'pm.booking'):
            if not _has_model(model_name):
                continue
            Model = request.env[model_name].sudo()
            m_fields = Model._fields
            date_field = next(
                (f for f in ('appointment_date', 'date', 'booking_date', 'start_date') if f in m_fields),
                None,
            )
            if not date_field:
                continue

            if m_fields[date_field].type == 'datetime':
                day_start = f'{date_str} 00:00:00'
                day_end = f'{date_str} 23:59:59'
                domain = [(date_field, '>=', day_start), (date_field, '<=', day_end)]
            else:
                domain = [(date_field, '=', date_str)]

            if 'state' in m_fields:
                domain.append(('state', 'not in', list(CANCELLED_STATES)))

            for rec in Model.search(domain):
                slot_val = _get_field_value(
                    rec,
                    ('time_slot', 'slot', 'start_time', 'appointment_time', date_field),
                )
                label = rec.name if 'name' in m_fields and rec.name else 'Booked'
                _record_booking(slot_val, label)

        # 2. Check website/pending pm.enquiry records for the same date
        if _has_model('pm.enquiry'):
            Enquiry = request.env['pm.enquiry'].sudo()
            e_fields = Enquiry._fields
            date_field = next(
                (f for f in ('preferred_date', 'appointment_date', 'date', 'requested_date') if f in e_fields),
                None,
            )
            if date_field:
                domain = [(date_field, '=', date_str)]
                if 'state' in e_fields:
                    domain.append(('state', 'not in', list(CANCELLED_STATES)))
                for enq in Enquiry.search(domain):
                    slot_val = _get_field_value(
                        enq,
                        ('preferred_slot', 'time_slot', 'slot', 'preferred_time'),
                    )
                    if slot_val:
                        label = 'Pending Enquiry'
                        if 'service_id' in e_fields and enq.service_id:
                            label = f'{enq.service_id.name} (Enquiry)'
                        _record_booking(slot_val, label)

        return booked

    def _build_booking_slots(self, target_date):
        """Return all clinic slots split into free_slots and booked_slots for ``target_date``."""
        all_slots = _generate_clinic_slots(
            open_hour=CLINIC_INFO['open_hour'],
            close_hour=CLINIC_INFO['close_hour'],
        )
        booked_map = self._collect_booked_slots(target_date)

        free_slots = []
        booked_slots = []
        for slot in all_slots:
            entries = booked_map.get(slot['code'], [])
            slot_info = dict(slot)
            if entries:
                slot_info['is_booked'] = True
                slot_info['bookings'] = entries
                booked_slots.append(slot_info)
            else:
                slot_info['is_booked'] = False
                slot_info['bookings'] = []
                free_slots.append(slot_info)

        return all_slots, free_slots, booked_slots

    def _validate_booking_form(self, post, valid_slot_codes, booked_slot_codes):
        """Validate booking POST inputs and return ``(cleaned, errors)``."""
        errors = {}
        cleaned = {}

        # Owner / pet parent name
        name = (post.get('name') or post.get('owner_name') or post.get('contact_name') or '').strip()
        if not name:
            errors['name'] = 'Please enter your full name.'
        elif len(name) < 2:
            errors['name'] = 'Name must be at least 2 characters long.'
        cleaned['name'] = name

        # Phone: required, at least 10 digits
        phone_raw = (post.get('phone') or post.get('mobile') or '').strip()
        phone_digits = re.sub(r'\D', '', phone_raw)
        if not phone_raw:
            errors['phone'] = 'Please enter your phone number.'
        elif len(phone_digits) > 12 or not re.match(r'^(?:91|0)?[6-9]\d{9}$', phone_digits):
            errors['phone'] = 'Please enter a valid 10-digit Indian mobile number (e.g. 9876543210).'
        cleaned['phone'] = phone_raw
        cleaned['phone_digits'] = phone_digits

        # Email: required, valid format
        email = (post.get('email') or '').strip()
        if not email:
            errors['email'] = 'Please enter your email address.'
        elif not EMAIL_RE.match(email):
            errors['email'] = 'Please enter a valid email address (e.g. name@example.com).'
        cleaned['email'] = email

        # Pet details (optional)
        cleaned['pet_name'] = (post.get('pet_name') or '').strip()
        cleaned['pet_breed'] = (post.get('pet_breed') or post.get('breed') or '').strip()
        species_raw = (post.get('species') or '').strip().lower()
        cleaned['species'] = species_raw if species_raw in ('dog', 'cat') else ''
        cleaned['notes'] = (post.get('notes') or post.get('message') or '').strip()
        # Optional Pet Photo upload (PNG/JPG/WEBP, max 2 MB)
        cleaned['pet_photo'] = False
        _up = request.httprequest.files.get('pet_photo')
        if _up and getattr(_up, 'filename', ''):
            _raw = _up.read()
            _ct = (_up.content_type or '').lower()
            if _ct not in ('image/png', 'image/jpeg', 'image/jpg', 'image/webp'):
                errors['pet_photo'] = 'Please upload a PNG, JPG, or WEBP image.'
            elif len(_raw) > 2 * 1024 * 1024:
                errors['pet_photo'] = 'Pet photo must be 2 MB or smaller.'
            elif _raw:
                import base64 as _b64
                cleaned['pet_photo'] = _b64.b64encode(_raw).decode('ascii')

        # Preferred date
        date_raw = (post.get('preferred_date') or post.get('date') or '').strip()
        today = _clinic_today()
        if not date_raw:
            errors['date'] = 'Please select a preferred appointment date.'
            selected_date = today
        else:
            parsed_date = _parse_date(date_raw)
            if not parsed_date:
                errors['date'] = 'Please enter a valid date in YYYY-MM-DD format.'
                selected_date = today
            elif parsed_date < today:
                errors['date'] = 'Appointment date cannot be in the past.'
                selected_date = parsed_date
            else:
                selected_date = parsed_date
        cleaned['date'] = selected_date

        # Time slot (optional, validated when provided)
        slot_raw = (post.get('time_slot') or post.get('slot') or post.get('preferred_slot') or '').strip()
        if slot_raw:
            normalized_slot = _normalize_slot_code(slot_raw)
            if not normalized_slot or normalized_slot not in valid_slot_codes:
                errors['time_slot'] = 'Please choose a valid time slot between 9:00 AM and 8:00 PM.'
            elif 'date' not in errors and normalized_slot in booked_slot_codes:
                errors['time_slot'] = 'That time slot is already booked. Please choose a free slot.'
            cleaned['time_slot'] = normalized_slot or slot_raw
        else:
            cleaned['time_slot'] = ''

        # Service ID (validate when supplied)
        service_raw = post.get('service_id')
        cleaned['service_id'] = None
        if service_raw not in (None, False, ''):
            svc_id = _parse_int(service_raw)
            if not svc_id or not _has_model('pm.service'):
                errors['service_id'] = 'Selected service is invalid.'
            else:
                svc = request.env['pm.service'].sudo().browse(svc_id).exists()
                if not svc:
                    errors['service_id'] = 'Selected service could not be found.'
                else:
                    cleaned['service_id'] = svc.id

        # Optional related records (staff, room, kennel)
        for param, model_name, label in (
            ('staff_id', 'pm.staff', 'staff member'),
            ('room_id', 'pm.room', 'room'),
            ('kennel_id', 'pm.kennel', 'kennel'),
        ):
            raw_id = post.get(param)
            cleaned[param] = None
            if raw_id not in (None, False, ''):
                rec_id = _parse_int(raw_id)
                if not rec_id:
                    errors[param] = f'Selected {label} is invalid.'
                elif _has_model(model_name):
                    rec = request.env[model_name].sudo().browse(rec_id).exists()
                    if not rec:
                        errors[param] = f'Selected {label} could not be found.'
                    else:
                        cleaned[param] = rec.id

        # Dog/Cat species <-> Kennel match guard
        if post.get('species') and not cleaned.get('species'):
            errors['species'] = 'Please select either Dog or Cat.'
        if cleaned.get('kennel_id') and _has_model('pm.kennel'):
            _ken = request.env['pm.kennel'].sudo().browse(cleaned['kennel_id']).exists()
            _kt = (_ken.pet_type or '').strip().lower() if _ken and 'pet_type' in _ken._fields else ''
            if _kt in ('dog', 'cat') and not cleaned.get('species'):
                errors['species'] = f'Please select Pet Species (Dog or Cat) before choosing a {_kt.title()} Kennel.'
            elif _kt in ('dog', 'cat') and cleaned.get('species') != _kt:
                errors['kennel_id'] = f'Species mismatch! You selected {cleaned["species"].title()}, so please choose a {cleaned["species"].title()} Kennel (not {_ken.name}, which is for {_kt.title()}s).'
        return cleaned, errors

    def _create_enquiry(self, cleaned):
        """Create a ``pm.enquiry`` record with ``source='website'``."""
        Enquiry = request.env['pm.enquiry'].sudo()
        e_fields = Enquiry._fields

        vals = {
            'source': 'website',
        }

        # Name field
        if 'name' in e_fields:
            if 'owner_name' not in e_fields: vals['name'] = cleaned['name']
        elif 'contact_name' in e_fields:
            vals['contact_name'] = cleaned['name']
        if 'owner_name' in e_fields:
            vals['owner_name'] = cleaned['name']

        # Contact fields
        if 'phone' in e_fields:
            vals['phone'] = cleaned['phone']
        elif 'mobile' in e_fields:
            vals['mobile'] = cleaned['phone']
        if 'email' in e_fields:
            vals['email'] = cleaned['email']

        # Pet info
        if cleaned['pet_name'] and 'pet_name' in e_fields:
            vals['pet_name'] = cleaned['pet_name']
        if cleaned['pet_breed'] and 'pet_breed' in e_fields:
            vals['pet_breed'] = cleaned['pet_breed']
        if cleaned.get('pet_photo') and 'pet_photo' in e_fields:
            vals['pet_photo'] = cleaned['pet_photo']

        # Schedule fields
        date_str = cleaned['date'].strftime('%Y-%m-%d')
        if cleaned.get('time_slot'):
            _m = re.match(r'^(\d{1,2}):(\d{2})(?:\s*(AM|PM))?', cleaned['time_slot'].strip(), re.I)
            if _m:
                _hh, _mm, _ap = int(_m.group(1)), int(_m.group(2)), (_m.group(3) or '').upper()
                if _ap == 'PM' and _hh < 12: _hh += 12
                if _ap == 'AM' and _hh == 12: _hh = 0
                from datetime import datetime as _dt, timedelta as _td
                date_str = (_dt(cleaned['date'].year, cleaned['date'].month, cleaned['date'].day, _hh, _mm) - _td(hours=5, minutes=30)).strftime('%Y-%m-%d %H:%M:%S')
        for df in ('preferred_date', 'appointment_date', 'date', 'requested_date'):
            if df in e_fields:
                vals[df] = date_str
                break

        if cleaned['time_slot']:
            for sf in ('preferred_slot', 'time_slot', 'slot', 'preferred_time'):
                if sf in e_fields:
                    vals[sf] = cleaned['time_slot']
                    break

        # Linked selections
        if cleaned.get('species') and 'species' in e_fields:
            vals['species'] = cleaned['species']
        for fk in ('service_id', 'staff_id', 'room_id', 'kennel_id'):
            if cleaned.get(fk) and fk in e_fields:
                vals[fk] = cleaned[fk]

        # Notes / summary fallback if optional fields aren't present on pm.enquiry
        note_parts = []
        if cleaned['notes']:
            note_parts.append(cleaned['notes'])
        if cleaned['pet_name'] and 'pet_name' not in e_fields:
            note_parts.append(f"Pet: {cleaned['pet_name']}")
        if cleaned['pet_breed'] and 'pet_breed' not in e_fields:
            note_parts.append(f"Breed: {cleaned['pet_breed']}")
        if cleaned['time_slot'] and not any(
            sf in e_fields for sf in ('preferred_slot', 'time_slot', 'slot', 'preferred_time')
        ):
            note_parts.append(f"Preferred slot: {cleaned['time_slot']}")

        notes_text = '\n'.join(note_parts)
        if notes_text:
            for nf in ('notes', 'message', 'description', 'remarks'):
                if nf in e_fields:
                    vals[nf] = notes_text
                    break

        return Enquiry.create(vals)

    def _build_booking_context(self, selected_date, form_data=None, errors=None, success=False, enquiry=None, confirmation_message=None):
        """Assemble the template context shared by GET and POST /pashumitra/book."""
        _, service_cards = self._get_services()
        staff_list = self._get_staff()
        rooms = self._get_rooms()
        kennels = self._get_kennels()
        all_slots, free_slots, booked_slots = self._build_booking_slots(selected_date)

        return {
            'clinic': CLINIC_INFO,
            'services': service_cards,
            'staff_list': staff_list,
            'senior_groomers': [s for s in staff_list if s['is_groomer'] and s['is_senior']],
            'rooms': rooms,
            'kennels': kennels,
            'available_kennels_count': sum(1 for k in kennels if k['is_available']),
            'selected_date': selected_date.strftime('%Y-%m-%d'),
            'today_date': _clinic_today().strftime('%Y-%m-%d'),
            'all_slots': all_slots,
            'free_slots': free_slots,
            'booked_slots': booked_slots,
            'form_data': form_data or {},
            'errors': errors or {},
            'success': success,
            'enquiry': enquiry,
            'confirmation_message': confirmation_message,
        }

    # ------------------------------------------------------------------
    # 1. Landing Page
    # ------------------------------------------------------------------

    @http.route('/pashumitra', type='http', auth='public', website=True, sitemap=True, methods=['GET'])
    def pashumitra_landing(self, **kw):
        """Landing page for PashuMitra Ahmedabad."""
        _, service_cards = self._get_services()
        values = {
            'clinic': CLINIC_INFO,
            'services': service_cards,
            'book_url': '/pashumitra/book',
            'check_kennels_url': '/pashumitra/book#kennels',
        }
        return request.render('pashumitra_clinic.website_landing_page', values)

    # ------------------------------------------------------------------
    # 2. Online Booking Form & Live Slots
    # ------------------------------------------------------------------

    @http.route('/pashumitra/book', type='http', auth='public', website=True, sitemap=True, methods=['GET', 'POST'])
    def pashumitra_book(self, **post):
        """Render the online booking form and handle enquiry submissions."""
        today = _clinic_today()

        if request.httprequest.method == 'POST':
            raw_date = post.get('preferred_date') or post.get('date')
            parsed_date = _parse_date(raw_date)
            slot_date = parsed_date if parsed_date else today

            all_slots, _, booked_slots = self._build_booking_slots(slot_date)
            valid_slot_codes = {s['code'] for s in all_slots}
            booked_slot_codes = {s['code'] for s in booked_slots}

            cleaned, errors = self._validate_booking_form(post, valid_slot_codes, booked_slot_codes)

            form_data = {
                'name': (post.get('name') or post.get('owner_name') or post.get('contact_name') or '').strip(),
                'phone': (post.get('phone') or post.get('mobile') or '').strip(),
                'email': (post.get('email') or '').strip(),
                'pet_name': (post.get('pet_name') or '').strip(),
                'pet_breed': (post.get('pet_breed') or post.get('breed') or '').strip(),
                'preferred_date': (raw_date or '').strip(),
                'time_slot': (post.get('time_slot') or post.get('slot') or post.get('preferred_slot') or '').strip(),
                'service_id': str(post.get('service_id') or '').strip(),
                'staff_id': str(post.get('staff_id') or '').strip(),
                'room_id': str(post.get('room_id') or '').strip(),
                'kennel_id': str(post.get('kennel_id') or '').strip(),
                'species': (post.get('species') or '').strip().lower(),
                'notes': (post.get('notes') or post.get('message') or '').strip(),
            }

            if errors:
                ctx = self._build_booking_context(
                    selected_date=slot_date,
                    form_data=form_data,
                    errors=errors,
                    success=False,
                )
                return request.render('pashumitra_clinic.website_booking_page', ctx)

            try:
                enquiry = self._create_enquiry(cleaned)
            except (ValidationError, UserError, ValueError) as exc:
                _logger.warning('Booking validation error on /pashumitra/book: %s', exc)
                errors['general'] = str(exc) or 'Could not submit your booking request. Please review your details.'
                ctx = self._build_booking_context(
                    selected_date=slot_date,
                    form_data=form_data,
                    errors=errors,
                    success=False,
                )
                return request.render('pashumitra_clinic.website_booking_page', ctx)
            except Exception:
                _logger.exception('Unexpected error while creating pm.enquiry from /pashumitra/book')
                errors['general'] = (
                    'Sorry, we could not process your booking right now. '
                    'Please try again or call us at ' + CLINIC_INFO['phone'] + '.'
                )
                ctx = self._build_booking_context(
                    selected_date=slot_date,
                    form_data=form_data,
                    errors=errors,
                    success=False,
                )
                return request.render('pashumitra_clinic.website_booking_page', ctx)

            ref = _get_field_value(enquiry, ('reference', 'code', 'name'), default=f'#{enquiry.id}')
            slot_msg = f" at {cleaned['time_slot']}" if cleaned['time_slot'] else ''
            confirmation_message = (
                f"Thank you, {cleaned['name']}! Your booking enquiry ({ref}) for "
                f"{cleaned['date'].strftime('%d %b %Y')}{slot_msg} has been received. "
                f"Our PashuMitra Ahmedabad team will confirm shortly."
            )

            ctx = self._build_booking_context(
                selected_date=cleaned['date'],
                form_data={},
                errors={},
                success=True,
                enquiry=enquiry,
                confirmation_message=confirmation_message,
            )
            return request.render('pashumitra_clinic.website_booking_page', ctx)

        # GET request
        raw_date = post.get('date') or post.get('preferred_date')
        selected_date = _parse_date(raw_date) or today
        date_warning = None
        if raw_date and not _parse_date(raw_date):
            date_warning = 'Invalid date provided. Showing live slots for today instead.'

        ctx = self._build_booking_context(
            selected_date=selected_date,
            form_data={
                'preferred_date': selected_date.strftime('%Y-%m-%d'),
                'service_id': str(post.get('service_id') or '').strip(),
                'kennel_id': str(post.get('kennel_id') or '').strip(),
                'species': (post.get('species') or '').strip().lower(),
            },
            errors={'date': date_warning} if date_warning else {},
            success=False,
        )
        return request.render('pashumitra_clinic.website_booking_page', ctx)

    # ------------------------------------------------------------------
    # 3. Digital Pet Health Card
    # ------------------------------------------------------------------

    @http.route('/pashumitra/health-card/<string:token>', type='http', auth='public', website=True, methods=['GET'])
    def pashumitra_health_card(self, token, **kw):
        """Display the Digital Health Card for the pet matching ``health_token``."""
        clean_token = (token or '').strip()
        if not clean_token or not _has_model('pm.pet'):
            return request.not_found()

        Pet = request.env['pm.pet'].sudo()
        if 'health_token' not in Pet._fields:
            return request.not_found()

        pet = Pet.search([('health_token', '=', clean_token)], limit=1)
        if not pet:
            return request.not_found()

        today = _clinic_today()

        # Photo URL (standard Odoo image endpoint when an image field is populated)
        image_field = next(
            (f for f in ('image_1920', 'photo', 'image', 'image_512', 'image_128') if f in Pet._fields and pet[f]),
            None,
        )
        photo_url = f'/web/image/pm.pet/{pet.id}/{image_field}' if image_field else False

        # Core pet details
        breed_val = _get_field_value(pet, ('breed', 'breed_id'), default='Mixed / Unknown')
        breed_display = breed_val.name if hasattr(breed_val, 'name') else str(breed_val)

        weight_val = _get_field_value(pet, ('weight', 'weight_kg'), default=False)
        if weight_val not in (None, False, ''):
            try:
                w = float(weight_val)
                weight_display = f'{int(w) if w.is_integer() else round(w, 2)} kg'
            except (TypeError, ValueError):
                weight_display = str(weight_val)
        else:
            weight_display = 'Not recorded'

        allergies = _get_field_value(pet, ('allergies', 'allergy_notes', 'known_allergies'), default='None reported')
        temperament = _get_field_value(pet, ('temperament', 'behavior', 'notes_temperament'), default='Not specified')

        # Active wellness badge
        wellness_active = False
        wellness_plan_name = ''
        for flag in ('has_active_wellness', 'is_wellness_active', 'wellness_active', 'active_wellness'):
            if flag in Pet._fields and bool(pet[flag]):
                wellness_active = True
                break
        if 'wellness_plan_id' in Pet._fields and pet.wellness_plan_id:
            plan = pet.wellness_plan_id
            plan_state = _get_field_value(plan, ('state', 'status'), default='active')
            if str(plan_state).lower() in ('active', 'running', 'confirmed', 'valid'):
                wellness_active = True
                wellness_plan_name = plan.name if hasattr(plan, 'name') else str(plan)
        elif 'wellness_plan' in Pet._fields and pet.wellness_plan:
            wellness_active = True
            wellness_plan_name = str(pet.wellness_plan)

        # Medical visits (newest first)
        visit_records = []
        for rel in ('medical_visit_ids', 'visit_ids'):
            if rel in Pet._fields:
                visit_records = list(pet[rel])
                break
        if not visit_records:
            for model_name in ('pm.medical.visit', 'pm.visit'):
                if _has_model(model_name):
                    Visit = request.env[model_name].sudo()
                    if 'pet_id' in Visit._fields:
                        visit_records = list(Visit.search([('pet_id', '=', pet.id)]))
                        break

        visits = []
        for visit in visit_records:
            v_date = _get_field_value(visit, ('visit_date', 'date', 'create_date'), default=False)
            vet = _get_field_value(visit, ('vet_id', 'doctor_id', 'staff_id', 'vet_name'), default='')
            visits.append({
                'id': visit.id,
                'date': v_date,
                'reason': _get_field_value(visit, ('symptoms', 'reason', 'chief_complaint', 'title', 'name'), default='Clinic Visit'),
                'diagnosis': _get_field_value(visit, ('diagnosis', 'findings', 'summary'), default=''),
                'treatment': _get_field_value(visit, ('treatment_notes', 'treatment', 'prescription', 'notes'), default=''),
                'vet_name': vet.name if hasattr(vet, 'name') else str(vet),
                'record': visit,
            })
        visits.sort(key=lambda v: str(v['date'] or ''), reverse=True)

        # Vaccinations with Overdue / Due Soon / Up to Date badges
        vacc_records = []
        for rel in ('vaccination_ids', 'vaccine_ids'):
            if rel in Pet._fields:
                vacc_records = list(pet[rel])
                break
        if not vacc_records and _has_model('pm.vaccination'):
            Vacc = request.env['pm.vaccination'].sudo()
            if 'pet_id' in Vacc._fields:
                vacc_records = list(Vacc.search([('pet_id', '=', pet.id)]))

        vaccinations = []
        status_counts = {'overdue': 0, 'due_soon': 0, 'up_to_date': 0}
        for vacc in vacc_records:
            due_date = _get_field_value(vacc, ('next_due_date', 'due_date', 'expiry_date'), default=False)
            given_date = _get_field_value(vacc, ('date_given', 'given_date', 'administered_date', 'date'), default=False)
            status = _vaccination_status(due_date, today)
            status_counts[status['code']] += 1
            vaccine_name = _get_field_value(vacc, ('vaccine_name', 'vaccine_id', 'name'), default='Vaccination')
            vaccinations.append({
                'id': vacc.id,
                'name': vaccine_name.name if hasattr(vaccine_name, 'name') else str(vaccine_name),
                'given_date': given_date,
                'next_due_date': due_date,
                'status_code': status['code'],
                'status_label': status['label'],
                'badge_class': status['badge_class'],
                'batch_number': _get_field_value(vacc, ('batch_number', 'lot_number'), default=''),
                'record': vacc,
            })

        # Sort overdue first, then due soon, then up to date
        priority = {'overdue': 0, 'due_soon': 1, 'up_to_date': 2}
        vaccinations.sort(key=lambda v: (priority.get(v['status_code'], 3), str(v['next_due_date'] or '9999-12-31')))

        values = {
            'clinic': CLINIC_INFO,
            'pet': pet,
            'photo_url': photo_url,
            'breed': breed_display,
            'age_display': _compute_age_label(pet),
            'weight_display': weight_display,
            'allergies': allergies,
            'temperament': temperament,
            'wellness_active': wellness_active,
            'wellness_plan_name': wellness_plan_name,
            'visits': visits,
            'vaccinations': vaccinations,
            'vaccination_summary': status_counts,
            'today_date': today.strftime('%d %b %Y'),
        }
        return request.render('pashumitra_clinic.website_health_card_page', values)
