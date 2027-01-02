import re
import uuid
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class PmStaff(models.Model):
    _name = 'pm.staff'
    _description = 'Clinic Staff'

    name = fields.Char(string='Name', required=True)
    role = fields.Selection(
        [
            ('vet', 'Veterinarian'),
            ('groomer', 'Groomer'),
            ('caretaker', 'Caretaker'),
        ],
        string='Role',
        required=True,
    )
    is_senior = fields.Boolean(
        string='Senior Staff',
        help='Senior groomers are certified to handle anxious or reactive pets.',
    )
    phone = fields.Char(string='Phone')
    email = fields.Char(string='Email')
    user_id = fields.Many2one('res.users', string='Related User')
    active = fields.Boolean(default=True)


class PmRoom(models.Model):
    _name = 'pm.room'
    _description = 'Clinic Room / Grooming Bay'

    name = fields.Char(string='Room Name', required=True)
    room_type = fields.Selection(
        [
            ('consultation', 'Consultation Room'),
            ('grooming', 'Grooming Bay'),
        ],
        string='Room Type',
        required=True,
    )
    active = fields.Boolean(default=True)


class PmService(models.Model):
    _name = 'pm.service'
    _description = 'Clinic Service'

    name = fields.Char(string='Service Name', required=True)
    code = fields.Selection(
        [
            ('puppy_pack', 'Puppy Starter Pack'),
            ('grooming', 'Full Grooming Session'),
            ('wellness', 'Annual Wellness Plan'),
            ('boarding', 'Pet Boarding'),
            ('consultation', 'General Consultation'),
        ],
        string='Service Code',
        required=True,
    )
    category = fields.Selection(
        [
            ('medical', 'Medical'),
            ('grooming', 'Grooming'),
            ('boarding', 'Boarding'),
            ('pharmacy', 'Pharmacy'),
        ],
        string='Category',
        required=True,
    )
    price = fields.Float(string='Price (INR)', required=True, default=0.0)
    duration_minutes = fields.Integer(string='Duration (Minutes)', default=20)
    gst_rate = fields.Float(string='GST Rate (%)', default=18.0)
    description = fields.Text(string='Description')

    @api.constrains('price', 'duration_minutes', 'gst_rate')
    def _check_positive_values(self):
        for rec in self:
            if rec.price < 0:
                raise ValidationError('Service price cannot be negative.')
            if rec.duration_minutes < 0:
                raise ValidationError('Duration cannot be negative.')
            if rec.gst_rate < 0 or rec.gst_rate > 28:
                raise ValidationError('GST rate must be between 0% and 28%.')


class PmPet(models.Model):
    _name = 'pm.pet'
    _description = 'Pet Profile'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name asc'

    name = fields.Char(string='Pet Name', required=True, tracking=True)
    owner_id = fields.Many2one('res.partner', string='Pet Parent', required=True, tracking=True)
    species = fields.Selection(
        [('dog', 'Dog'), ('cat', 'Cat')],
        string='Species',
        required=True,
        tracking=True,
    )
    breed = fields.Char(string='Breed')
    birth_date = fields.Date(string='Birth Date')
    age_display = fields.Char(string='Age', compute='_compute_age_display')
    weight_kg = fields.Float(string='Current Weight (kg)', tracking=True)
    allergies = fields.Text(string='Allergies / Medical Alerts', tracking=True)
    temperament = fields.Selection(
        [
            ('calm', 'Calm'),
            ('anxious', 'Anxious'),
            ('reactive', 'Reactive'),
        ],
        string='Temperament',
        default='calm',
        required=True,
        tracking=True,
    )
    photo = fields.Binary(string='Pet Photo')
    vaccine_cert = fields.Binary(string='Vaccination Certificate')
    vaccine_cert_name = fields.Char(string='Certificate Filename')
    active_wellness_plan = fields.Boolean(
        string='Active Wellness Plan',
        compute='_compute_active_wellness_plan',
    )
    visit_ids = fields.One2many('pm.visit', 'pet_id', string='Medical Visits')
    vaccination_ids = fields.One2many('pm.vaccination', 'pet_id', string='Vaccinations')
    boarding_ids = fields.One2many('pm.boarding', 'pet_id', string='Boarding Stays')
    appointment_ids = fields.One2many('pm.appointment', 'pet_id', string='Appointments')
    bill_ids = fields.One2many('pm.bill', 'pet_id', string='Bills')
    visit_count = fields.Integer(string='Visits Count', compute='_compute_counts')
    vaccination_count = fields.Integer(string='Vaccinations Count', compute='_compute_counts')
    boarding_count = fields.Integer(string='Boardings Count', compute='_compute_counts')
    bill_count = fields.Integer(string='Bills Count', compute='_compute_counts')
    health_token = fields.Char(
        string='Health Card Token',
        default=lambda self: str(uuid.uuid4()),
        copy=False,
    )

    def _compute_counts(self):
        for rec in self:
            rec.visit_count = len(rec.visit_ids)
            rec.vaccination_count = len(rec.vaccination_ids)
            rec.boarding_count = len(rec.boarding_ids)
            rec.bill_count = len(rec.bill_ids)

    @api.depends('birth_date')
    def _compute_age_display(self):
        today = fields.Date.today()
        for rec in self:
            if not rec.birth_date:
                rec.age_display = 'Unknown'
                continue
            days = (today - rec.birth_date).days
            if days < 0:
                rec.age_display = 'Invalid date'
            elif days < 365:
                months = max(1, days // 30)
                rec.age_display = f'{months} month(s)'
            else:
                years = days // 365
                rem_months = (days % 365) // 30
                rec.age_display = f'{years} yr {rem_months} mo' if rem_months else f'{years} yr'

    def _compute_active_wellness_plan(self):
        today = fields.Date.today()
        if 'pm.wellness.plan' not in self.env:
            for rec in self:
                rec.active_wellness_plan = False
            return
        plans = self.env['pm.wellness.plan'].search([
            ('pet_id', 'in', self.ids),
            ('state', '=', 'active'),
            ('start_date', '<=', today),
            ('end_date', '>=', today),
        ])
        active_pet_ids = set(plans.mapped('pet_id').ids)
        for rec in self:
            rec.active_wellness_plan = rec.id in active_pet_ids

    @api.constrains('weight_kg', 'birth_date')
    def _check_pet_fields(self):
        today = fields.Date.today()
        for rec in self:
            if rec.weight_kg < 0:
                raise ValidationError('Pet weight cannot be negative.')
            if rec.birth_date and rec.birth_date > today:
                raise ValidationError('Birth date cannot be in the future.')


    def action_open_health_card(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': f'/pashumitra/health-card/{self.health_token}', 'target': 'new'}

    def action_print_health_card(self):
        self.ensure_one()
        return self.env.ref('pashumitra_clinic.action_report_pet_health_card').report_action(self)

class PmEnquiry(models.Model):
    _name = 'pm.enquiry'
    _description = 'Pet Clinic Enquiry'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(string='Enquiry Ref', default='New', copy=False, readonly=True)
    source = fields.Selection(
        [
            ('phone', 'Phone Call'),
            ('walk_in', 'Walk-In'),
            ('whatsapp', 'WhatsApp'),
            ('website', 'Website'),
        ],
        string='Source',
        default='phone',
        required=True,
        tracking=True,
    )
    owner_id = fields.Many2one('res.partner', string='Existing Owner')
    owner_name = fields.Char(string='Owner Name', required=True)
    phone = fields.Char(string='Phone', required=True)
    email = fields.Char(string='Email')
    pet_name = fields.Char(string='Pet Name')
    species = fields.Selection([('dog', 'Dog'), ('cat', 'Cat')], string='Species')
    breed = fields.Char(string='Breed')
    pet_photo = fields.Binary(string='Pet Photo')
    service_id = fields.Many2one('pm.service', string='Interested Service')
    preferred_date = fields.Datetime(string='Preferred Date/Time')
    notes = fields.Text(string='Notes')
    state = fields.Selection(
        [
            ('new', 'New'),
            ('contacted', 'Contacted'),
            ('converted', 'Converted'),
            ('lost', 'Lost'),
        ],
        string='Status',
        default='new',
        tracking=True,
    )
    appointment_id = fields.Many2one('pm.appointment', string='Created Appointment', readonly=True)
    boarding_id = fields.Many2one('pm.boarding', string='Created Boarding', readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('pm.enquiry') or 'New'
        return super().create(vals_list)

    @api.onchange('owner_id')
    def _onchange_owner_id(self):
        if self.owner_id:
            self.owner_name = self.owner_id.name
            self.phone = self.owner_id.phone or self.phone
            self.email = self.owner_id.email or self.email

    @api.constrains('email', 'phone')
    def _check_contact(self):
        email_re = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
        for rec in self:
            if rec.email and not email_re.match(rec.email.strip()):
                raise ValidationError('Please enter a valid email address.')
            digits = re.sub(r'\D', '', rec.phone or '')
            if len(digits) < 10:
                raise ValidationError('Phone number must contain at least 10 digits.')

    def action_mark_contacted(self):
        self.write({'state': 'contacted'})

    def action_mark_lost(self):
        self.write({'state': 'lost'})

    def _get_or_create_owner_and_pet(self):
        self.ensure_one()
        partner = self.owner_id
        if not partner:
            partner = self.env['res.partner'].create({
                'name': self.owner_name,
                'phone': self.phone,
                'email': self.email,
            })
            self.owner_id = partner
        pet = self.env['pm.pet'].search([
            ('owner_id', '=', partner.id),
            ('name', '=', self.pet_name or 'Pet'),
        ], limit=1)
        if not pet:
            pet = self.env['pm.pet'].create({
                'name': self.pet_name or f"{partner.name}'s Pet",
                'owner_id': partner.id,
                'species': self.species or 'dog',
                'breed': self.breed or '',
            })
        return partner, pet

    def action_convert_to_appointment(self):
        self.ensure_one()
        _partner, pet = self._get_or_create_owner_and_pet()

        service = self.service_id or self.env['pm.service'].search([], limit=1)
        role = 'groomer' if service and service.category == 'grooming' else 'vet'
        room_type = 'grooming' if role == 'groomer' else 'consultation'

        staff_domain = [('role', '=', role)]
        if role == 'groomer' and pet.temperament in ('anxious', 'reactive'):
            staff_domain.append(('is_senior', '=', True))
        staff = self.env['pm.staff'].search(staff_domain, limit=1) or self.env['pm.staff'].search([], limit=1)
        room = self.env['pm.room'].search([('room_type', '=', room_type)], limit=1) or self.env['pm.room'].search([], limit=1)

        if not (service and staff and room):
            raise ValidationError('Please configure at least one Service, Staff member, and Room first.')

        appt = self.env['pm.appointment'].create({
            'pet_id': pet.id,
            'service_id': service.id,
            'staff_id': staff.id,
            'room_id': room.id,
            'start_datetime': self.preferred_date or fields.Datetime.now() + timedelta(hours=1),
            'notes': self.notes,
            'enquiry_id': self.id,
        })
        self.write({'state': 'converted', 'appointment_id': appt.id})
        return {
            'type': 'ir.actions.act_window',
            'name': 'Appointment',
            'res_model': 'pm.appointment',
            'res_id': appt.id,
            'view_mode': 'form',
        }

    def action_convert_to_boarding(self):
        self.ensure_one()
        _partner, pet = self._get_or_create_owner_and_pet()

        check_in = self.preferred_date.date() if self.preferred_date else fields.Date.today()
        check_out = check_in + timedelta(days=1)
        kennels = self.env['pm.kennel'].get_available_kennels(check_in, check_out, pet.species)
        if not kennels:
            raise ValidationError(f'No free {pet.species} kennel available for {check_in} to {check_out}.')

        boarding = self.env['pm.boarding'].create({
            'pet_id': pet.id,
            'kennel_id': kennels[0].id,
            'check_in': check_in,
            'check_out': check_out,
            'rate_per_night': kennels[0].rate_per_night,
            'special_diet': self.notes or '',
        })
        self.write({'state': 'converted', 'boarding_id': boarding.id})
        return {
            'type': 'ir.actions.act_window',
            'name': 'Boarding Stay',
            'res_model': 'pm.boarding',
            'res_id': boarding.id,
            'view_mode': 'form',
        }


class PmAppointment(models.Model):
    _name = 'pm.appointment'
    _description = 'Clinic & Grooming Appointment'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'start_datetime desc'

    name = fields.Char(string='Reference', default='New', copy=False, readonly=True)
    pet_id = fields.Many2one('pm.pet', string='Pet', required=True, tracking=True)
    owner_id = fields.Many2one(
        'res.partner',
        string='Pet Parent',
        related='pet_id.owner_id',
        store=True,
    )
    service_id = fields.Many2one('pm.service', string='Service', required=True, tracking=True)
    staff_id = fields.Many2one('pm.staff', string='Vet / Groomer', required=True, tracking=True)
    room_id = fields.Many2one('pm.room', string='Room / Bay', required=True, tracking=True)
    start_datetime = fields.Datetime(string='Start Time', required=True, tracking=True)
    end_datetime = fields.Datetime(
        string='End Time',
        compute='_compute_end_datetime',
        store=True,
    )
    is_emergency = fields.Boolean(string='Emergency Walk-In', tracking=True)
    reminder_sent = fields.Boolean(string='Reminder Sent', readonly=True)
    notes = fields.Text(string='Notes')
    state = fields.Selection(
        [
            ('draft', 'Draft'),
            ('confirmed', 'Confirmed'),
            ('in_progress', 'In Progress'),
            ('done', 'Done'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        default='draft',
        tracking=True,
    )
    enquiry_id = fields.Many2one('pm.enquiry', string='Source Enquiry', readonly=True)
    bill_id = fields.Many2one('pm.bill', string='Bill', readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('pm.appointment') or 'New'
        return super().create(vals_list)

    @api.depends('start_datetime', 'service_id.duration_minutes')
    def _compute_end_datetime(self):
        for rec in self:
            if rec.start_datetime:
                mins = rec.service_id.duration_minutes or 20
                rec.end_datetime = rec.start_datetime + timedelta(minutes=mins)
            else:
                rec.end_datetime = False

    @api.constrains('start_datetime', 'end_datetime', 'staff_id', 'room_id', 'pet_id', 'is_emergency', 'state')
    def _check_appointment_rules(self):
        for rec in self:
            if rec.state == 'cancelled' or not rec.start_datetime or not rec.end_datetime:
                continue

            if not rec.is_emergency:
                local_start = fields.Datetime.context_timestamp(rec.with_context(tz=rec.env.user.tz or 'Asia/Kolkata'), rec.start_datetime)
                local_end = fields.Datetime.context_timestamp(rec.with_context(tz=rec.env.user.tz or 'Asia/Kolkata'), rec.end_datetime)
                if local_start.hour < 9 or local_end.hour > 20 or (local_end.hour == 20 and local_end.minute > 0):
                    raise ValidationError(
                        'Appointments must be within clinic hours (9:00 AM to 8:00 PM). '
                        'Tick "Emergency Walk-In" to override.'
                    )

            if (
                rec.staff_id.role == 'groomer'
                and rec.pet_id.temperament in ('anxious', 'reactive')
                and not rec.staff_id.is_senior
            ):
                raise ValidationError(
                    f'{rec.pet_id.name} is {rec.pet_id.temperament}. '
                    'Only a Senior Groomer may be assigned.'
                )

            overlap = self.search([
                ('id', '!=', rec.id),
                ('state', '!=', 'cancelled'),
                ('start_datetime', '<', rec.end_datetime),
                ('end_datetime', '>', rec.start_datetime),
                '|',
                ('staff_id', '=', rec.staff_id.id),
                ('room_id', '=', rec.room_id.id),
            ], limit=1)
            if overlap:
                raise ValidationError(
                    f'Double-booking conflict with {overlap.name} '
                    f'({overlap.staff_id.name} / {overlap.room_id.name})!'
                )

    def action_confirm(self):
        self.write({'state': 'confirmed'})

    def action_start(self):
        self.write({'state': 'in_progress'})

    def action_done(self):
        self.write({'state': 'done'})

    def action_cancel(self):
        self.write({'state': 'cancelled'})

    def action_send_reminder(self):
        for rec in self:
            rec.message_post(
                body=f'Reminder logged for {rec.owner_id.name}: {rec.pet_id.name} '
                     f'has {rec.service_id.name} at {rec.start_datetime}.'
            )
            rec.reminder_sent = True

    def action_create_visit(self):
        self.ensure_one()
        existing = self.env['pm.visit'].search([('appointment_id', '=', self.id)], limit=1)
        if existing:
            return {
                'type': 'ir.actions.act_window',
                'res_model': 'pm.visit',
                'res_id': existing.id,
                'view_mode': 'form',
            }
        visit = self.env['pm.visit'].create({
            'pet_id': self.pet_id.id,
            'vet_id': self.staff_id.id,
            'appointment_id': self.id,
            'weight_kg': self.pet_id.weight_kg,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': 'Medical Visit',
            'res_model': 'pm.visit',
            'res_id': visit.id,
            'view_mode': 'form',
        }

    def action_create_bill(self):
        self.ensure_one()
        if self.bill_id:
            return {
                'type': 'ir.actions.act_window',
                'res_model': 'pm.bill',
                'res_id': self.bill_id.id,
                'view_mode': 'form',
            }
        bill = self.env['pm.bill'].create({
            'pet_id': self.pet_id.id,
            'line_ids': [(0, 0, {
                'line_type': self.service_id.category,
                'service_id': self.service_id.id,
                'description': self.service_id.name,
                'quantity': 1.0,
                'unit_price': self.service_id.price,
                'gst_rate': self.service_id.gst_rate,
            })],
        })
        self.bill_id = bill.id
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'pm.bill',
            'res_id': bill.id,
            'view_mode': 'form',
        }

    @api.model
    def _cron_send_appointment_reminders(self):
        now = fields.Datetime.now()
        tomorrow_start = now + timedelta(days=1)
        tomorrow_end = now + timedelta(days=2)
        appts = self.search([
            ('state', '=', 'confirmed'),
            ('reminder_sent', '=', False),
            ('start_datetime', '>=', tomorrow_start),
            ('start_datetime', '<', tomorrow_end),
        ])
        for rec in appts:
            rec.action_send_reminder()
