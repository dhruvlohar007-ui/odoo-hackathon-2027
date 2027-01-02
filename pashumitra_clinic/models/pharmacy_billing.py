from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class PmProduct(models.Model):
    _name = 'pm.product'
    _description = 'PashuMitra Pharmacy & Retail Product'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name, id'

    name = fields.Char(string='Product Name', required=True, tracking=True)
    category = fields.Selection(
        selection=[
            ('vaccine', 'Vaccine'),
            ('medicine', 'Medicine'),
            ('food', 'Pet Food'),
            ('accessory', 'Accessory'),
        ],
        string='Category',
        required=True,
        default='medicine',
        tracking=True,
    )
    batch_number = fields.Char(string='Batch Number', tracking=True)
    expiry_date = fields.Date(string='Expiry Date', tracking=True)
    qty_available = fields.Float(string='Quantity Available', default=0.0, tracking=True)
    min_stock_qty = fields.Float(string='Minimum Stock Qty', default=5.0)
    unit_price = fields.Float(string='Unit Price (₹)', required=True, default=0.0, tracking=True)
    gst_rate = fields.Float(string='GST Rate (%)', default=12.0)

    is_low_stock = fields.Boolean(
        string='Low Stock',
        compute='_compute_stock_status',
        store=True,
    )
    is_expiring_soon = fields.Boolean(
        string='Expiring Soon (≤30d)',
        compute='_compute_expiry_status',
        store=True,
    )
    is_expired = fields.Boolean(
        string='Expired',
        compute='_compute_expiry_status',
        store=True,
    )
    active = fields.Boolean(default=True)

    @api.depends('qty_available', 'min_stock_qty')
    def _compute_stock_status(self):
        for rec in self:
            rec.is_low_stock = rec.qty_available <= rec.min_stock_qty

    @api.depends('expiry_date')
    def _compute_expiry_status(self):
        today = fields.Date.context_today(self)
        soon_limit = today + timedelta(days=30)
        for rec in self:
            if rec.expiry_date:
                rec.is_expired = rec.expiry_date < today
                rec.is_expiring_soon = today <= rec.expiry_date <= soon_limit
            else:
                rec.is_expired = False
                rec.is_expiring_soon = False

    @api.constrains('qty_available', 'min_stock_qty', 'unit_price', 'gst_rate')
    def _check_numeric_values(self):
        for rec in self:
            if rec.qty_available < 0:
                raise ValidationError(_('Available quantity cannot be negative.'))
            if rec.min_stock_qty < 0:
                raise ValidationError(_('Minimum stock quantity cannot be negative.'))
            if rec.unit_price < 0:
                raise ValidationError(_('Unit price cannot be negative.'))
            if not (0.0 <= rec.gst_rate <= 28.0):
                raise ValidationError(_('GST rate must be between 0% and 28%.'))


class PmWellnessPlan(models.Model):
    _name = 'pm.wellness.plan'
    _description = 'Annual Wellness Plan'
    _order = 'id desc'

    name = fields.Char(
        string='Plan Reference',
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _('New'),
    )
    owner_id = fields.Many2one('res.partner', string='Pet Owner', required=True)
    pet_id = fields.Many2one('pm.pet', string='Pet', required=True)
    start_date = fields.Date(
        string='Start Date',
        required=True,
        default=fields.Date.context_today,
    )
    end_date = fields.Date(
        string='End Date',
        required=True,
        default=lambda self: fields.Date.context_today(self) + timedelta(days=365),
    )
    price = fields.Float(string='Plan Price (₹)', default=8000.0)
    discount_percent = fields.Float(string='Pharmacy Discount (%)', default=10.0)
    state = fields.Selection(
        selection=[
            ('active', 'Active'),
            ('expired', 'Expired'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        default='active',
        required=True,
    )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('pm.wellness.plan') or _('New')
            if vals.get('pet_id') and not vals.get('owner_id'):
                pet = self.env['pm.pet'].browse(vals['pet_id'])
                if pet.owner_id:
                    vals['owner_id'] = pet.owner_id.id
        return super().create(vals_list)

    @api.onchange('pet_id')
    def _onchange_pet_id(self):
        if self.pet_id and self.pet_id.owner_id:
            self.owner_id = self.pet_id.owner_id

    @api.onchange('start_date')
    def _onchange_start_date(self):
        if self.start_date:
            self.end_date = self.start_date + timedelta(days=365)

    @api.constrains('start_date', 'end_date', 'price', 'discount_percent')
    def _check_dates_and_amounts(self):
        for rec in self:
            if rec.start_date and rec.end_date and rec.end_date <= rec.start_date:
                raise ValidationError(_('End date must be after start date.'))
            if rec.price < 0:
                raise ValidationError(_('Plan price cannot be negative.'))
            if not (0.0 <= rec.discount_percent <= 100.0):
                raise ValidationError(_('Discount percent must be between 0% and 100%.'))


class PmBill(models.Model):
    _name = 'pm.bill'
    _description = 'PashuMitra GST Bill'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'bill_date desc, id desc'

    name = fields.Char(
        string='Bill Number',
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _('New'),
        tracking=True,
    )
    pet_id = fields.Many2one('pm.pet', string='Pet', required=True, tracking=True)
    owner_id = fields.Many2one(
        'res.partner',
        string='Owner',
        related='pet_id.owner_id',
        store=True,
        readonly=True,
    )
    bill_date = fields.Date(
        string='Bill Date',
        required=True,
        default=fields.Date.context_today,
        tracking=True,
    )
    line_ids = fields.One2many('pm.bill.line', 'bill_id', string='Bill Lines')

    medical_subtotal = fields.Float(
        string='Medical & Pharmacy Subtotal',
        compute='_compute_totals',
        store=True,
    )
    service_subtotal = fields.Float(
        string='Grooming, Boarding & Wellness Subtotal',
        compute='_compute_totals',
        store=True,
    )
    discount_total = fields.Float(
        string='Total Discount',
        compute='_compute_totals',
        store=True,
    )
    gst_total = fields.Float(
        string='Total GST',
        compute='_compute_totals',
        store=True,
    )
    grand_total = fields.Float(
        string='Grand Total',
        compute='_compute_totals',
        store=True,
    )
    amount_paid = fields.Float(string='Amount Paid', default=0.0, tracking=True)
    balance_due = fields.Float(
        string='Balance Due',
        compute='_compute_balance_due',
        store=True,
    )
    payment_mode = fields.Selection(
        selection=[
            ('cash', 'Cash'),
            ('card', 'Card'),
            ('upi', 'UPI'),
        ],
        string='Payment Mode',
        tracking=True,
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('confirmed', 'Confirmed'),
            ('partial', 'Partially Paid'),
            ('paid', 'Paid'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status',
        default='draft',
        required=True,
        tracking=True,
    )
    stock_deducted = fields.Boolean(
        string='Stock Deducted',
        default=False,
        readonly=True,
        copy=False,
    )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('pm.bill') or _('New')
        return super().create(vals_list)

    @api.depends(
        'line_ids.line_type',
        'line_ids.quantity',
        'line_ids.unit_price',
        'line_ids.discount_percent',
        'line_ids.subtotal',
        'line_ids.gst_amount',
        'line_ids.total',
    )
    def _compute_totals(self):
        for bill in self:
            med_sub = 0.0
            svc_sub = 0.0
            disc_tot = 0.0
            gst_tot = 0.0
            grand_tot = 0.0
            for line in bill.line_ids:
                gross = line.quantity * line.unit_price
                disc_tot += gross * (line.discount_percent / 100.0)
                if line.line_type in ('medical', 'pharmacy'):
                    med_sub += line.subtotal
                else:
                    svc_sub += line.subtotal
                gst_tot += line.gst_amount
                grand_tot += line.total
            bill.medical_subtotal = round(med_sub, 2)
            bill.service_subtotal = round(svc_sub, 2)
            bill.discount_total = round(disc_tot, 2)
            bill.gst_total = round(gst_tot, 2)
            bill.grand_total = round(grand_tot, 2)

    @api.depends('grand_total', 'amount_paid')
    def _compute_balance_due(self):
        for bill in self:
            bill.balance_due = round(max(bill.grand_total - bill.amount_paid, 0.0), 2)

    @api.constrains('amount_paid')
    def _check_amount_paid(self):
        for bill in self:
            if bill.amount_paid < 0:
                raise ValidationError(_('Amount paid cannot be negative.'))

    def _deduct_stock(self):
        self.ensure_one()
        if self.stock_deducted:
            return
        today = fields.Date.context_today(self)
        product_qty = {}
        for line in self.line_ids:
            if line.product_id:
                product_qty[line.product_id] = product_qty.get(line.product_id, 0.0) + line.quantity

        for product, qty in product_qty.items():
            if product.expiry_date and product.expiry_date < today:
                raise UserError(_(
                    'Cannot bill expired product "%(product)s" (Batch: %(batch)s, Expired: %(date)s).',
                    product=product.name,
                    batch=product.batch_number or 'N/A',
                    date=product.expiry_date,
                ))
            if product.qty_available < qty:
                raise UserError(_(
                    'Insufficient stock for "%(product)s". Required: %(req)s, Available: %(avail)s.',
                    product=product.name,
                    req=qty,
                    avail=product.qty_available,
                ))

        for product, qty in product_qty.items():
            product.qty_available -= qty
        self.stock_deducted = True

    def _restore_stock(self):
        self.ensure_one()
        if not self.stock_deducted:
            return
        for line in self.line_ids:
            if line.product_id:
                line.product_id.qty_available += line.quantity
        self.stock_deducted = False

    def action_confirm(self):
        for bill in self:
            if bill.state != 'draft':
                raise UserError(_('Only draft bills can be confirmed.'))
            if not bill.line_ids:
                raise UserError(_('Please add at least one line item before confirming the bill.'))
            bill._deduct_stock()
            if not bill.line_ids or bill.grand_total <= 0:
                raise ValidationError('Please add at least one Bill Line before confirming this bill.')
            if round(bill.amount_paid, 2) >= round(bill.grand_total, 2):
                bill.state = 'paid'
            elif bill.amount_paid > 0:
                bill.state = 'partial'
            else:
                bill.state = 'confirmed'

    def action_mark_paid(self):
        for bill in self:
            if bill.state == 'cancelled':
                raise UserError(_('Cannot mark a cancelled bill as paid.'))
            if not bill.line_ids:
                raise UserError(_('Please add at least one line item before marking as paid.'))
            if not bill.stock_deducted:
                bill._deduct_stock()
            bill.amount_paid = bill.grand_total
            bill.state = 'paid'

    def action_cancel(self):
        for bill in self:
            if bill.state == 'cancelled':
                continue
            if bill.stock_deducted:
                bill._restore_stock()
            bill.state = 'cancelled'



    def action_print_gst_bill(self):
        self.ensure_one()
        return self.env.ref('pashumitra_clinic.action_report_clinic_gst_bill').report_action(self)

class PmBillLine(models.Model):
    _name = 'pm.bill.line'
    _description = 'PashuMitra Bill Line'

    bill_id = fields.Many2one('pm.bill', string='Bill', required=True, ondelete='cascade')
    line_type = fields.Selection(
        selection=[
            ('medical', 'Medical'),
            ('pharmacy', 'Pharmacy'),
            ('grooming', 'Grooming'),
            ('boarding', 'Boarding'),
            ('wellness', 'Wellness Plan'),
        ],
        string='Type',
        required=True,
        default='medical',
    )
    service_id = fields.Many2one('pm.service', string='Service')
    product_id = fields.Many2one('pm.product', string='Product')
    description = fields.Char(string='Description', required=True)
    quantity = fields.Float(string='Qty', required=True, default=1.0)
    unit_price = fields.Float(string='Unit Price (₹)', required=True, default=0.0)
    discount_percent = fields.Float(string='Discount (%)', default=0.0)
    gst_rate = fields.Float(string='GST (%)', default=12.0)

    subtotal = fields.Float(string='Taxable Subtotal', compute='_compute_amounts', store=True)
    gst_amount = fields.Float(string='GST Amount', compute='_compute_amounts', store=True)
    total = fields.Float(string='Line Total', compute='_compute_amounts', store=True)

    @api.depends('quantity', 'unit_price', 'discount_percent', 'gst_rate')
    def _compute_amounts(self):
        for line in self:
            gross = line.quantity * line.unit_price
            sub = gross * (1.0 - (line.discount_percent / 100.0))
            gst = sub * (line.gst_rate / 100.0)
            line.subtotal = round(sub, 2)
            line.gst_amount = round(gst, 2)
            line.total = round(sub + gst, 2)

    def _apply_wellness_discount_if_eligible(self):
        for line in self:
            if (
                line.line_type == 'pharmacy'
                and line.bill_id
                and line.bill_id.pet_id
                and line.bill_id.pet_id.active_wellness_plan
                and not line.discount_percent
            ):
                line.discount_percent = 10.0

    @api.onchange('product_id')
    def _onchange_product_id(self):
        if self.product_id:
            self.description = self.product_id.name
            self.unit_price = self.product_id.unit_price
            self.gst_rate = self.product_id.gst_rate
            self.line_type = 'medical' if self.product_id.category == 'vaccine' else 'pharmacy'
            self._apply_wellness_discount_if_eligible()

    @api.onchange('service_id')
    def _onchange_service_id(self):
        if self.service_id:
            svc = self.service_id
            self.description = svc.name
            price = getattr(svc, 'price', None)
            if price is None:
                price = getattr(svc, 'unit_price', 0.0)
            self.unit_price = price or 0.0
            svc_type = getattr(svc, 'service_type', None) or getattr(svc, 'category', None)
            if svc_type in ('medical', 'pharmacy', 'grooming', 'boarding', 'wellness'):
                self.line_type = svc_type
            gst = getattr(svc, 'gst_rate', None)
            if gst is not None:
                self.gst_rate = gst
            elif self.line_type in ('grooming', 'boarding', 'wellness'):
                self.gst_rate = 18.0
            else:
                self.gst_rate = 12.0
            self._apply_wellness_discount_if_eligible()

    @api.onchange('line_type', 'bill_id')
    def _onchange_line_type_or_bill(self):
        self._apply_wellness_discount_if_eligible()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('product_id'):
                product = self.env['pm.product'].browse(vals['product_id'])
                vals.setdefault('description', product.name)
                vals.setdefault('unit_price', product.unit_price)
                vals.setdefault('gst_rate', product.gst_rate)
                if not vals.get('line_type'):
                    vals['line_type'] = 'medical' if product.category == 'vaccine' else 'pharmacy'

            if vals.get('service_id'):
                svc = self.env['pm.service'].browse(vals['service_id'])
                vals.setdefault('description', svc.name)
                if 'unit_price' not in vals:
                    vals['unit_price'] = getattr(svc, 'price', getattr(svc, 'unit_price', 0.0)) or 0.0
                if not vals.get('line_type'):
                    svc_type = getattr(svc, 'service_type', None) or getattr(svc, 'category', None)
                    if svc_type in ('medical', 'pharmacy', 'grooming', 'boarding', 'wellness'):
                        vals['line_type'] = svc_type
                if 'gst_rate' not in vals:
                    gst = getattr(svc, 'gst_rate', None)
                    if gst is not None:
                        vals['gst_rate'] = gst

            if vals.get('line_type') == 'pharmacy' and vals.get('bill_id') and not vals.get('discount_percent'):
                bill = self.env['pm.bill'].browse(vals['bill_id'])
                if bill.pet_id and bill.pet_id.active_wellness_plan:
                    vals['discount_percent'] = 10.0

        return super().create(vals_list)

    @api.constrains('quantity', 'unit_price', 'discount_percent', 'gst_rate')
    def _check_line_values(self):
        for line in self:
            if line.quantity <= 0:
                raise ValidationError(_('Quantity must be greater than zero.'))
            if line.unit_price < 0:
                raise ValidationError(_('Unit price cannot be negative.'))
            if not (0.0 <= line.discount_percent <= 100.0):
                raise ValidationError(_('Discount percent must be between 0% and 100%.'))
            if not (0.0 <= line.gst_rate <= 28.0):
                raise ValidationError(_('GST rate must be between 0% and 28%.'))
