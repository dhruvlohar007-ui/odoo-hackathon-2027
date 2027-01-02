from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class PmVisit(models.Model):
    _name = 'pm.visit'
    _description = 'Veterinary Medical Visit'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'visit_date desc'

    name = fields.Char(string='Visit Ref', default='New', copy=False, readonly=True)
    pet_id = fields.Many2one('pm.pet', string='Pet', required=True, tracking=True)
    vet_id = fields.Many2one(
        'pm.staff',
        string='Veterinarian',
        required=True,
        domain=[('role', '=', 'vet')],
        tracking=True,
    )
    appointment_id = fields.Many2one('pm.appointment', string='Appointment')
    visit_date = fields.Datetime(string='Visit Date', default=fields.Datetime.now, required=True)
    weight_kg = fields.Float(string='Weight (kg)')
    symptoms = fields.Text(string='Symptoms')
    diagnosis = fields.Text(string='Diagnosis')
    treatment_notes = fields.Text(string='Treatment Notes')
    prescription_ids = fields.One2many('pm.prescription.line', 'visit_id', string='Prescriptions')
    bill_id = fields.Many2one('pm.bill', string='Bill', readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('pm.visit') or 'New'
        records = super().create(vals_list)
        for rec in records:
            if rec.weight_kg > 0:
                rec.pet_id.weight_kg = rec.weight_kg
        return records

    def write(self, vals):
        res = super().write(vals)
        if 'weight_kg' in vals:
            for rec in self:
                if rec.weight_kg > 0:
                    rec.pet_id.weight_kg = rec.weight_kg
        return res

    @api.constrains('weight_kg')
    def _check_weight(self):
        for rec in self:
            if rec.weight_kg < 0:
                raise ValidationError('Weight cannot be negative.')

    def action_create_bill(self):
        self.ensure_one()
        if self.bill_id:
            return {
                'type': 'ir.actions.act_window',
                'res_model': 'pm.bill',
                'res_id': self.bill_id.id,
                'view_mode': 'form',
            }
        lines = []
        if self.appointment_id and self.appointment_id.service_id:
            svc = self.appointment_id.service_id
            lines.append((0, 0, {
                'line_type': svc.category,
                'service_id': svc.id,
                'description': svc.name,
                'quantity': 1.0,
                'unit_price': svc.price,
                'gst_rate': svc.gst_rate,
            }))
        for px in self.prescription_ids:
            lines.append((0, 0, {
                'line_type': 'pharmacy',
                'product_id': px.product_id.id,
                'description': px.product_id.name,
                'quantity': px.quantity,
                'unit_price': px.product_id.unit_price,
                'gst_rate': px.product_id.gst_rate,
            }))
        bill = self.env['pm.bill'].create({
            'pet_id': self.pet_id.id,
            'line_ids': lines,
        })
        self.bill_id = bill.id
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'pm.bill',
            'res_id': bill.id,
            'view_mode': 'form',
        }


class PmPrescriptionLine(models.Model):
    _name = 'pm.prescription.line'
    _description = 'Prescription Line'

    visit_id = fields.Many2one('pm.visit', string='Visit', required=True, ondelete='cascade')
    product_id = fields.Many2one('pm.product', string='Medicine', required=True)
    dosage = fields.Char(string='Dosage')
    duration_days = fields.Integer(string='Duration (Days)', default=5)
    quantity = fields.Float(string='Qty', default=1.0)
    instructions = fields.Char(string='Instructions')

    @api.constrains('quantity', 'duration_days')
    def _check_qty(self):
        for rec in self:
            if rec.quantity <= 0:
                raise ValidationError('Prescription quantity must be greater than zero.')
            if rec.duration_days < 0:
                raise ValidationError('Duration cannot be negative.')


class PmVaccination(models.Model):
    _name = 'pm.vaccination'
    _description = 'Pet Vaccination Record'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'next_due_date asc'

    pet_id = fields.Many2one('pm.pet', string='Pet', required=True, tracking=True)
    owner_id = fields.Many2one('res.partner', string='Pet Parent', related='pet_id.owner_id', store=True)
    vaccine_name = fields.Char(string='Vaccine Name', required=True, tracking=True)
    date_given = fields.Date(string='Date Given', default=fields.Date.today, required=True)
    next_due_date = fields.Date(string='Next Due Date', required=True, tracking=True)
    batch_number = fields.Char(string='Batch Number')
    vet_id = fields.Many2one('pm.staff', string='Given By Vet', domain=[('role', '=', 'vet')])
    certificate = fields.Binary(string='Certificate')
    status = fields.Selection(
        [
            ('up_to_date', 'Up to Date'),
            ('due_soon', 'Due Soon'),
            ('overdue', 'Overdue'),
        ],
        string='Status',
        compute='_compute_status',
        store=True,
    )
    alert_sent = fields.Boolean(string='Alert Sent')

    @api.depends('next_due_date')
    def _compute_status(self):
        today = fields.Date.today()
        soon = today + timedelta(days=14)
        for rec in self:
            if not rec.next_due_date or rec.next_due_date < today:
                rec.status = 'overdue'
            elif rec.next_due_date <= soon:
                rec.status = 'due_soon'
            else:
                rec.status = 'up_to_date'

    @api.constrains('date_given', 'next_due_date')
    def _check_dates(self):
        for rec in self:
            if rec.date_given and rec.next_due_date and rec.next_due_date < rec.date_given:
                raise ValidationError('Next due date cannot be before date given.')

    @api.model
    def _cron_check_vaccination_alerts(self):
        records = self.search([])
        records._compute_status()
        alerts = records.filtered(lambda r: r.status in ('due_soon', 'overdue') and not r.alert_sent)
        for rec in alerts:
            rec.message_post(
                body=f'Vaccination Alert ({rec.status.replace("_", " ").title()}): '
                     f'{rec.vaccine_name} for {rec.pet_id.name} (Owner: {rec.owner_id.name}) '
                     f'due on {rec.next_due_date}.'
            )
            rec.alert_sent = True


class PmKennel(models.Model):
    _name = 'pm.kennel'
    _description = 'Boarding Kennel'

    name = fields.Char(string='Kennel Code', required=True)
    pet_type = fields.Selection([('dog', 'Dog'), ('cat', 'Cat')], string='For Species', required=True)
    rate_per_night = fields.Float(string='Rate / Night (INR)', default=900.0)
    active = fields.Boolean(default=True)

    @api.model
    def get_available_kennels(self, check_in, check_out, pet_type):
        booked_ids = self.env['pm.boarding'].search([
            ('state', '!=', 'cancelled'),
            ('check_in', '<', check_out),
            ('check_out', '>', check_in),
        ]).mapped('kennel_id').ids
        return self.search([
            ('pet_type', '=', pet_type),
            ('active', '=', True),
            ('id', 'not in', booked_ids),
        ])


class PmBoarding(models.Model):
    _name = 'pm.boarding'
    _description = 'Pet Boarding Stay'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'check_in desc'

    name = fields.Char(string='Boarding Ref', default='New', copy=False, readonly=True)
    pet_id = fields.Many2one('pm.pet', string='Pet', required=True, tracking=True)
    owner_id = fields.Many2one('res.partner', string='Pet Parent', related='pet_id.owner_id', store=True)
    kennel_id = fields.Many2one('pm.kennel', string='Kennel', required=True, tracking=True)
    check_in = fields.Date(string='Check-In', required=True, tracking=True)
    check_out = fields.Date(string='Check-Out', required=True, tracking=True)
    nights = fields.Integer(string='Nights', compute='_compute_totals', store=True)
    rate_per_night = fields.Float(string='Rate / Night (INR)', default=900.0)
    total_amount = fields.Float(string='Total (INR)', compute='_compute_totals', store=True)
    advance_required = fields.Float(string='50% Advance Required', compute='_compute_totals', store=True)
    advance_paid = fields.Float(string='Advance Paid', default=0.0, tracking=True)
    special_diet = fields.Text(string='Special Diet')
    medication_notes = fields.Text(string='Medication Notes')
    state = fields.Selection(
        [
            ('draft', 'Draft'),
            ('confirmed', 'Confirmed'),
            ('checked_in', 'Checked In'),
            ('checked_out', 'Checked Out'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        default='draft',
        tracking=True,
    )
    care_log_ids = fields.One2many('pm.boarding.care', 'boarding_id', string='Daily Care Checklist')
    bill_id = fields.Many2one('pm.bill', string='Bill', readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('pm.boarding') or 'New'
        return super().create(vals_list)

    @api.onchange('kennel_id')
    def _onchange_kennel_id(self):
        if self.kennel_id:
            self.rate_per_night = self.kennel_id.rate_per_night

    @api.depends('check_in', 'check_out', 'rate_per_night')
    def _compute_totals(self):
        for rec in self:
            if rec.check_in and rec.check_out and rec.check_out > rec.check_in:
                rec.nights = (rec.check_out - rec.check_in).days
            else:
                rec.nights = 0
            rec.total_amount = rec.nights * rec.rate_per_night
            rec.advance_required = rec.total_amount * 0.5

    @api.constrains('check_in', 'check_out', 'kennel_id', 'pet_id', 'state', 'advance_paid')
    def _check_boarding_rules(self):
        for rec in self:
            if rec.advance_paid < 0:
                raise ValidationError('Advance paid cannot be negative.')
            if rec.state == 'cancelled':
                continue
            if rec.check_in and rec.check_out and rec.check_out <= rec.check_in:
                raise ValidationError('Check-out date must be after check-in date.')
            if rec.pet_id.species != rec.kennel_id.pet_type:
                raise ValidationError(
                    f'Cannot place a {rec.pet_id.species} in kennel {rec.kennel_id.name} '
                    f'(reserved for {rec.kennel_id.pet_type}s).'
                )
            overlap = self.search([
                ('id', '!=', rec.id),
                ('kennel_id', '=', rec.kennel_id.id),
                ('state', '!=', 'cancelled'),
                ('check_in', '<', rec.check_out),
                ('check_out', '>', rec.check_in),
            ], limit=1)
            if overlap:
                raise ValidationError(
                    f'Kennel {rec.kennel_id.name} is already booked by {overlap.name} '
                    f'({overlap.check_in} to {overlap.check_out}).'
                )

    def action_confirm(self):
        for rec in self:
            rec.state = 'confirmed'
            existing_dates = set(rec.care_log_ids.mapped('care_date'))
            logs = []
            current = rec.check_in
            while current < rec.check_out:
                if current not in existing_dates:
                    logs.append((0, 0, {'care_date': current}))
                current += timedelta(days=1)
            if logs:
                rec.write({'care_log_ids': logs})

    def action_check_in(self):
        self.write({'state': 'checked_in'})

    def action_check_out(self):
        self.write({'state': 'checked_out'})

    def action_cancel(self):
        self.write({'state': 'cancelled'})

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
            'amount_paid': self.advance_paid,
            'line_ids': [(0, 0, {
                'line_type': 'boarding',
                'description': f'Pet Boarding ({self.kennel_id.name}, {self.nights} nights)',
                'quantity': float(self.nights),
                'unit_price': self.rate_per_night,
                'gst_rate': 18.0,
            })],
        })
        self.bill_id = bill.id
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'pm.bill',
            'res_id': bill.id,
            'view_mode': 'form',
        }


class PmBoardingCare(models.Model):
    _name = 'pm.boarding.care'
    _description = 'Daily Boarding Care Checklist'
    _order = 'care_date asc'

    boarding_id = fields.Many2one('pm.boarding', string='Boarding Stay', required=True, ondelete='cascade')
    care_date = fields.Date(string='Date', required=True)
    morning_meal_done = fields.Boolean(string='Morning Meal')
    evening_meal_done = fields.Boolean(string='Evening Meal')
    medication_done = fields.Boolean(string='Medication Given')
    walk_done = fields.Boolean(string='Walk Done')
    photo = fields.Binary(string='Daily Photo Update')
    caretaker_id = fields.Many2one('pm.staff', string='Caretaker', domain=[('role', '=', 'caretaker')])
    notes = fields.Char(string='Notes')