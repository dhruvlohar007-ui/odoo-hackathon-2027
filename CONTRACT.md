# PashuMitra Pet Care — Odoo 20.0 Team Contract

Module folder: pashumitra_clinic
Depends:       ['base', 'mail', 'website']
Version:       20.0.1.0.0
Application:   True

## STRICT ODOO 20.0 RULES (DO NOT BREAK!)
1. Security: ONLY use `security/ir.access.csv` (NO `ir.model.access.csv`, NO `ir.rule`!).
   Header: `id,name,model_id,group_id/id,operation,domain`
   - `model_id` = dotted model name (e.g. `pm.pet`, NOT `model_pm_pet`)
   - `operation` = ordered subset of `crud` (e.g. `r`, `ru`, `cru`, `crud`)
   - Blank `group_id/id` = global restriction, NOT permission!
2. Groups (`security/groups.xml`): `res.groups` uses `privilege_id` (pointing to `res.groups.privilege`), NOT `category_id`. In Python use `user.group_ids`, NOT `user.groups_id`.
3. Views: use `<list>` (NOT `<tree>`), `invisible="..."` / `readonly="..."` (NOT `attrs=`), and `<chatter/>` (NOT `<div class="oe_chatter">`).
4. Do NOT rename any model, field, selection key, button, or XML ID below.
5. Only edit YOUR assigned files!

## Security Group XML IDs
- `pashumitra_clinic.group_pm_staff`   (Front Desk / Caretaker — basic access)
- `pashumitra_clinic.group_pm_vet`     (Veterinarian — medical & visits)
- `pashumitra_clinic.group_pm_manager` (Clinic Manager / Owner — full access, billing, analytics)

## Exact Models, Fields & Methods

### 1. `pm.staff` (3 Vets, 4 Groomers)
Fields: `name` (Char, req), `role` (Selection: `vet`/`groomer`/`caretaker`), `is_senior` (Boolean — senior groomer handles anxious/reactive dogs!), `phone` (Char), `email` (Char), `user_id` (Many2one `res.users`), `active` (Boolean, default True)

### 2. `pm.room` (2 Consultation Rooms, 1 Grooming Bay)
Fields: `name` (Char, req), `room_type` (Selection: `consultation`/`grooming`), `active` (Boolean, default True)

### 3. `pm.service` (4 Core Services)
Fields: `name` (Char, req), `code` (Selection: `puppy_pack`/`grooming`/`wellness`/`boarding`/`consultation`), `category` (Selection: `medical`/`grooming`/`boarding`/`pharmacy`), `price` (Float, req), `duration_minutes` (Integer — 20 for vet, 60 for grooming), `gst_rate` (Float, default 18.0), `description` (Text)

### 4. `pm.pet` (Linked to family `res.partner`)
Inherits: `['mail.thread', 'mail.activity.mixin']`
Fields: `name` (Char, req), `owner_id` (Many2one `res.partner`, req), `species` (Selection: `dog`/`cat`, req), `breed` (Char), `birth_date` (Date), `age_display` (Char, compute), `weight_kg` (Float), `allergies` (Text), `temperament` (Selection: `calm`/`anxious`/`reactive`, default `calm`), `photo` (Binary), `vaccine_cert` (Binary), `vaccine_cert_name` (Char), `active_wellness_plan` (Boolean, compute), `visit_ids` (One2many `pm.visit` `pet_id`), `vaccination_ids` (One2many `pm.vaccination` `pet_id`), `boarding_ids` (One2many `pm.boarding` `pet_id`), `appointment_ids` (One2many `pm.appointment` `pet_id`), `bill_ids` (One2many `pm.bill` `pet_id`), `health_token` (Char, default uuid4 for portal health card URL)

### 5. `pm.enquiry` (Calls, Walk-ins, WhatsApp → 1-click convert!)
Inherits: `['mail.thread', 'mail.activity.mixin']`
Fields: `name` (Char, seq `ENQ/0001`), `source` (Selection: `phone`/`walk_in`/`whatsapp`/`website`), `owner_id` (Many2one `res.partner`), `owner_name` (Char, req), `phone` (Char, req), `email` (Char), `pet_name` (Char), `species` (Selection: `dog`/`cat`), `breed` (Char), `service_id` (Many2one `pm.service`), `preferred_date` (Datetime), `notes` (Text), `state` (Selection: `new`/`contacted`/`converted`/`lost`, default `new`), `appointment_id` (Many2one `pm.appointment`), `boarding_id` (Many2one `pm.boarding`)
Buttons: `action_mark_contacted()`, `action_convert_to_appointment()` (creates `res.partner` + `pm.pet` if missing & opens `pm.appointment` with zero re-typing!), `action_mark_lost()`

### 6. `pm.appointment` (Vet 20 min / Grooming 60 min, 9 AM–8 PM)
Inherits: `['mail.thread', 'mail.activity.mixin']`
Fields: `name` (Char, seq `APT/0001`), `pet_id` (Many2one `pm.pet`, req), `owner_id` (Many2one `res.partner`, related `pet_id.owner_id`, store=True), `service_id` (Many2one `pm.service`, req), `staff_id` (Many2one `pm.staff`, req), `room_id` (Many2one `pm.room`, req), `start_datetime` (Datetime, req), `end_datetime` (Datetime, compute from duration_minutes, store=True), `is_emergency` (Boolean), `reminder_sent` (Boolean), `notes` (Text), `state` (Selection: `draft`/`confirmed`/`in_progress`/`done`/`cancelled`, default `draft`), `enquiry_id` (Many2one `pm.enquiry`), `bill_id` (Many2one `pm.bill`)
Rules (`@api.constrains`):
- Clinic hours: 9:00 AM – 8:00 PM (unless `is_emergency=True`)
- NO overlap for same `staff_id` OR same `room_id` (among non-cancelled records)
- If `pet_id.temperament` in (`anxious`, `reactive`) and `staff_id.role == 'groomer'`, require `staff_id.is_senior == True`
Buttons: `action_confirm()`, `action_start()`, `action_done()`, `action_cancel()`, `action_create_bill()`, `action_send_reminder()`

### 7. `pm.visit` (Medical History & Prescriptions)
Inherits: `['mail.thread', 'mail.activity.mixin']`
Fields: `name` (Char, seq `VIS/0001`), `pet_id` (Many2one `pm.pet`, req), `vet_id` (Many2one `pm.staff`, req), `appointment_id` (Many2one `pm.appointment`), `visit_date` (Datetime, default now), `weight_kg` (Float), `symptoms` (Text), `diagnosis` (Text), `treatment_notes` (Text), `prescription_ids` (One2many `pm.prescription.line` `visit_id`), `bill_id` (Many2one `pm.bill`)
Buttons: `action_create_bill()` (updates `pet_id.weight_kg` on create/write!)

### 8. `pm.prescription.line`
Fields: `visit_id` (Many2one `pm.visit`, req, ondelete='cascade'), `product_id` (Many2one `pm.product`, req), `dosage` (Char), `duration_days` (Integer, default 5), `quantity` (Float, default 1.0), `instructions` (Char)

### 9. `pm.vaccination` (Auto due-date & alerts!)
Inherits: `['mail.thread', 'mail.activity.mixin']`
Fields: `pet_id` (Many2one `pm.pet`, req), `owner_id` (Many2one `res.partner`, related `pet_id.owner_id`, store=True), `vaccine_name` (Char, req — e.g. Rabies, 7-in-1), `date_given` (Date, req), `next_due_date` (Date, req), `batch_number` (Char), `vet_id` (Many2one `pm.staff`), `certificate` (Binary), `status` (Selection: `up_to_date`/`due_soon`/`overdue`, compute & store), `alert_sent` (Boolean)

### 10. `pm.kennel` (8 Dog, 4 Cat)
Fields: `name` (Char, req — e.g. D-01..D-08, C-01..C-04), `pet_type` (Selection: `dog`/`cat`, req), `rate_per_night` (Float, default 900.0), `active` (Boolean, default True)

### 11. `pm.boarding` (Overnight Stays + 50% Advance!)
Inherits: `['mail.thread', 'mail.activity.mixin']`
Fields: `name` (Char, seq `BRD/0001`), `pet_id` (Many2one `pm.pet`, req), `owner_id` (Many2one `res.partner`, related `pet_id.owner_id`, store=True), `kennel_id` (Many2one `pm.kennel`, req), `check_in` (Date, req), `check_out` (Date, req), `nights` (Integer, compute, store=True), `rate_per_night` (Float, default 900.0), `total_amount` (Float, compute, store=True), `advance_required` (Float, compute 50%, store=True), `advance_paid` (Float, default 0.0), `special_diet` (Text), `medication_notes` (Text), `state` (Selection: `draft`/`confirmed`/`checked_in`/`checked_out`/`cancelled`, default `draft`), `care_log_ids` (One2many `pm.boarding.care` `boarding_id`), `bill_id` (Many2one `pm.bill`)
Rules (`@api.constrains`):
- `check_out > check_in`
- `pet_id.species == kennel_id.pet_type` (no dog in cat kennel!)
- NO overlapping dates for same `kennel_id` (non-cancelled)
Buttons: `action_confirm()` (auto-generates daily care checklist rows!), `action_check_in()`, `action_check_out()`, `action_cancel()`, `action_create_bill()`

### 12. `pm.boarding.care` (Daily Feeding, Meds, Walks, Photo!)
Fields: `boarding_id` (Many2one `pm.boarding`, req, ondelete='cascade'), `care_date` (Date, req), `morning_meal_done` (Boolean), `evening_meal_done` (Boolean), `medication_done` (Boolean), `walk_done` (Boolean), `photo` (Binary), `caretaker_id` (Many2one `pm.staff`), `notes` (Char)

### 13. `pm.product` (Pharmacy & Pet Food Stock + Batch Expiry!)
Inherits: `['mail.thread', 'mail.activity.mixin']`
Fields: `name` (Char, req), `category` (Selection: `vaccine`/`medicine`/`food`/`accessory`, req), `batch_number` (Char), `expiry_date` (Date), `qty_available` (Float, default 0.0), `min_stock_qty` (Float, default 5.0), `unit_price` (Float, req), `gst_rate` (Float, default 12.0), `is_low_stock` (Boolean, compute, store=True), `is_expiring_soon` (Boolean, compute — <=30 days, store=True), `is_expired` (Boolean, compute, store=True)

### 14. `pm.wellness.plan` (₹8,000/yr — Unlimited checkups + 10% off pharmacy!)
Fields: `name` (Char, seq `WLP/0001`), `owner_id` (Many2one `res.partner`, req), `pet_id` (Many2one `pm.pet`, req), `start_date` (Date, req, default today), `end_date` (Date, req — +1 year), `price` (Float, default 8000.0), `discount_percent` (Float, default 10.0), `state` (Selection: `active`/`expired`/`cancelled`, default `active`)

### 15. `pm.bill` & `pm.bill.line` (GST Split + 10% Discount + Auto Stock Deduct!)
`pm.bill` inherits `['mail.thread', 'mail.activity.mixin']`
Fields: `name` (Char, seq `INV/0001`), `pet_id` (Many2one `pm.pet`, req), `owner_id` (Many2one `res.partner`, related `pet_id.owner_id`, store=True), `bill_date` (Date, default today), `line_ids` (One2many `pm.bill.line` `bill_id`), `medical_subtotal` (Float, compute, store=True), `service_subtotal` (Float, compute, store=True), `discount_total` (Float, compute, store=True), `gst_total` (Float, compute, store=True), `grand_total` (Float, compute, store=True), `amount_paid` (Float, default 0.0), `balance_due` (Float, compute, store=True), `payment_mode` (Selection: `cash`/`card`/`upi`), `state` (Selection: `draft`/`confirmed`/`partial`/`paid`/`cancelled`, default `draft`), `stock_deducted` (Boolean, default False)
Buttons: `action_confirm()` (auto-deducts `pm.product.qty_available` once!), `action_mark_paid()`, `action_cancel()`

`pm.bill.line`:
Fields: `bill_id` (Many2one `pm.bill`, req, ondelete='cascade'), `line_type` (Selection: `medical`/`pharmacy`/`grooming`/`boarding`/`wellness`, req), `service_id` (Many2one `pm.service`), `product_id` (Many2one `pm.product`), `description` (Char, req), `quantity` (Float, default 1.0), `unit_price` (Float, req), `discount_percent` (Float — auto 10% on `pharmacy` if pet has `active_wellness_plan`!), `gst_rate` (Float, default 18.0), `subtotal` (Float, compute, store=True), `gst_amount` (Float, compute, store=True), `total` (Float, compute, store=True)

## File Ownership (ZERO OVERLAP!)
- **Dhruv (Leader):**  `__init__.py`, `__manifest__.py`, `models/__init__.py`, `models/core.py` (models 1–6), `models/medical_boarding.py` (models 7–12), `CONTRACT.md`
- **Dali:**            `views/core_views.xml`, `views/medical_boarding_views.xml`, `views/pharmacy_billing_views.xml`, `views/menus.xml`
- **Pankaj:**          `models/pharmacy_billing.py` (models 13–15), `security/groups.xml`, `security/ir.access.csv`, `data/sequence_data.xml`, `data/demo_data.xml`
- **Priyal:**          `controllers/__init__.py`, `controllers/main.py`, `views/portal_templates.xml`, `reports/clinic_reports.xml`, `static/src/css/portal.css`