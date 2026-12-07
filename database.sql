-- =====================================================================
--  HRS LUBRICANT MANAGEMENT SYSTEM  -  database.sql
--  Creates the database, all 9 tables and realistic sample data.
--
--  How to run (any ONE of these):
--    1) MySQL Workbench : File > Open SQL Script > database.sql > Execute (lightning icon)
--    2) Command line    : mysql -u root -p < database.sql
--
--  WARNING: this script DROPS and recreates hrs_lubricant_db_v5.
--  Default admin login ->  username: admin   password: admin123
-- =====================================================================

DROP DATABASE IF EXISTS hrs_lubricant_db_v5;
CREATE DATABASE hrs_lubricant_db_v5 CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE hrs_lubricant_db_v5;

-- ---------------------------------------------------------------------
-- 1. users : admin accounts that can log in
-- ---------------------------------------------------------------------
CREATE TABLE users (
    user_id        INT AUTO_INCREMENT PRIMARY KEY,
    username       VARCHAR(50)  NOT NULL UNIQUE,
    password_hash  VARCHAR(255) NOT NULL,          -- Werkzeug hash, never plain text
    full_name      VARCHAR(100) NOT NULL,
    created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- 2. suppliers : companies we buy lubricants from
-- ---------------------------------------------------------------------
CREATE TABLE suppliers (
    supplier_id       INT AUTO_INCREMENT PRIMARY KEY,
    supplier_name     VARCHAR(120) NOT NULL,
    contact_number    VARCHAR(15)  NOT NULL UNIQUE,
    email             VARCHAR(120) NULL,
    address           VARCHAR(255) NOT NULL,
    products_supplied VARCHAR(255) NOT NULL,
    created_at        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- 3. products : lubricant inventory
-- ---------------------------------------------------------------------
CREATE TABLE products (
    product_id          INT AUTO_INCREMENT PRIMARY KEY,
    product_name        VARCHAR(120)  NOT NULL,
    brand               VARCHAR(80)   NOT NULL,
    category            VARCHAR(80)   NOT NULL,
    quantity            INT           NOT NULL DEFAULT 0,
    purchase_price      DECIMAL(10,2) NOT NULL,
    selling_price       DECIMAL(10,2) NOT NULL,
    low_stock_threshold INT           NOT NULL DEFAULT 10,
    supplier_id         INT           NULL,
    created_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_product_brand (product_name, brand),
    CONSTRAINT fk_products_supplier FOREIGN KEY (supplier_id)
        REFERENCES suppliers (supplier_id) ON DELETE SET NULL ON UPDATE CASCADE,
    CONSTRAINT chk_products_quantity CHECK (quantity >= 0),
    CONSTRAINT chk_products_prices   CHECK (purchase_price >= 0 AND selling_price >= 0)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- 4. customers
-- ---------------------------------------------------------------------
CREATE TABLE customers (
    customer_id   INT AUTO_INCREMENT PRIMARY KEY,
    customer_name VARCHAR(120) NOT NULL,
    phone         VARCHAR(15)  NOT NULL UNIQUE,
    email         VARCHAR(120) NULL,
    address       VARCHAR(255) NOT NULL,
    created_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- 5. sales : one row per invoice (header)
--    customer_id NULL = walk-in customer
-- ---------------------------------------------------------------------
CREATE TABLE sales (
    sale_id          INT AUTO_INCREMENT PRIMARY KEY,
    invoice_number   VARCHAR(40)   NOT NULL UNIQUE,
    customer_id      INT           NULL,
    sale_date        DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    subtotal         DECIMAL(12,2) NOT NULL,
    discount_percent DECIMAL(5,2)  NOT NULL DEFAULT 0.00,
    discount_amount  DECIMAL(12,2) NOT NULL DEFAULT 0.00,
    gst_percent      DECIMAL(5,2)  NOT NULL DEFAULT 18.00,
    gst_amount       DECIMAL(12,2) NOT NULL DEFAULT 0.00,
    total_amount     DECIMAL(12,2) NOT NULL,
    amount_paid      DECIMAL(12,2) NOT NULL DEFAULT 0.00,
    payment_status   ENUM('Paid','Partial','Pending') NOT NULL DEFAULT 'Pending',
    promised_date    DATE          NULL,          -- date the customer promised to pay the balance
    promise_note     VARCHAR(255)  NULL,
    created_by       INT           NULL,
    CONSTRAINT fk_sales_customer FOREIGN KEY (customer_id)
        REFERENCES customers (customer_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_sales_user FOREIGN KEY (created_by)
        REFERENCES users (user_id) ON DELETE SET NULL ON UPDATE CASCADE,
    INDEX idx_sales_date (sale_date)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- 6. sale_items : products inside each invoice (lines)
-- ---------------------------------------------------------------------
CREATE TABLE sale_items (
    sale_item_id INT AUTO_INCREMENT PRIMARY KEY,
    sale_id      INT           NOT NULL,
    product_id   INT           NOT NULL,
    quantity     INT           NOT NULL,
    unit_price   DECIMAL(10,2) NOT NULL,      -- price at the time of sale
    line_total   DECIMAL(12,2) NOT NULL,
    CONSTRAINT fk_items_sale FOREIGN KEY (sale_id)
        REFERENCES sales (sale_id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_items_product FOREIGN KEY (product_id)
        REFERENCES products (product_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT chk_items_quantity CHECK (quantity > 0)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- 7. payments : every payment received, for an invoice OR a service job
-- ---------------------------------------------------------------------
CREATE TABLE payments (
    payment_id     INT AUTO_INCREMENT PRIMARY KEY,
    sale_id        INT           NULL,          -- filled when the payment is for an invoice
    service_id     INT           NULL,          -- filled when the payment is for a service job
    amount         DECIMAL(12,2) NOT NULL,
    payment_method ENUM('Cash','UPI','Bank Transfer') NOT NULL,
    payment_date   DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reference_no   VARCHAR(60)   NULL,
    notes          VARCHAR(255)  NULL,
    CONSTRAINT fk_payments_sale FOREIGN KEY (sale_id)
        REFERENCES sales (sale_id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT chk_payments_amount CHECK (amount > 0)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- 8. service_records : vehicle service / repair jobs (one row per job)
--    customer_id is optional (links to a registered customer if chosen)
--    total_cost = (parts_total + labour_charge) + GST
-- ---------------------------------------------------------------------
CREATE TABLE service_records (
    service_id          INT AUTO_INCREMENT PRIMARY KEY,
    service_number      VARCHAR(40)   NOT NULL UNIQUE,      -- e.g. HRS-SRV-00001
    customer_id         INT           NULL,
    customer_name       VARCHAR(120)  NOT NULL,
    contact_number      VARCHAR(15)   NOT NULL,
    vehicle_number      VARCHAR(20)   NOT NULL,
    vehicle_model       VARCHAR(80)   NOT NULL,
    service_type        VARCHAR(40)   NOT NULL,
    odometer_km         INT           NULL,
    service_date        DATE          NOT NULL,
    next_service_date   DATE          NULL,                 -- reminder date
    service_description TEXT          NOT NULL,
    other_parts         VARCHAR(255)  NULL,                 -- parts not taken from stock (free text)
    parts_total         DECIMAL(10,2) NOT NULL DEFAULT 0.00,
    labour_charge       DECIMAL(10,2) NOT NULL DEFAULT 0.00,
    gst_percent         DECIMAL(5,2)  NOT NULL DEFAULT 18.00,
    gst_amount          DECIMAL(10,2) NOT NULL DEFAULT 0.00,
    total_cost          DECIMAL(10,2) NOT NULL,
    amount_paid         DECIMAL(10,2) NOT NULL DEFAULT 0.00,
    payment_status      ENUM('Paid','Partial','Pending') NOT NULL DEFAULT 'Pending',
    promised_date       DATE          NULL,             -- date the customer promised to pay the balance
    promise_note        VARCHAR(255)  NULL,
    created_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_service_customer FOREIGN KEY (customer_id)
        REFERENCES customers (customer_id) ON DELETE SET NULL ON UPDATE CASCADE,
    CONSTRAINT chk_service_odometer CHECK (odometer_km IS NULL OR odometer_km >= 0),
    INDEX idx_service_vehicle (vehicle_number),
    INDEX idx_service_next (next_service_date)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- 9. service_items : lubricants taken from stock for a service job
--    (stock is reduced automatically, exactly like a sale)
-- ---------------------------------------------------------------------
CREATE TABLE service_items (
    service_item_id INT AUTO_INCREMENT PRIMARY KEY,
    service_id      INT           NOT NULL,
    product_id      INT           NOT NULL,
    quantity        INT           NOT NULL,
    unit_price      DECIMAL(10,2) NOT NULL,     -- price at the time of service
    line_total      DECIMAL(12,2) NOT NULL,
    CONSTRAINT fk_sitems_service FOREIGN KEY (service_id)
        REFERENCES service_records (service_id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_sitems_product FOREIGN KEY (product_id)
        REFERENCES products (product_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT chk_sitems_quantity CHECK (quantity > 0)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- 10. bill_followups : reminder history of unpaid bills
--     one row per WhatsApp reminder sent, and per customer reply noted
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS bill_followups (
    followup_id       INT AUTO_INCREMENT PRIMARY KEY,
    sale_id           INT          NULL,          -- filled for an invoice
    service_id        INT          NULL,          -- filled for a service job
    kind              ENUM('Reminder','Reply') NOT NULL,
    message           TEXT         NOT NULL,      -- the WhatsApp text sent, or the customer's reply
    new_promised_date DATE         NULL,          -- set when a reply changed the promised date
    created_at        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_followups_sale FOREIGN KEY (sale_id)
        REFERENCES sales (sale_id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_followups_service FOREIGN KEY (service_id)
        REFERENCES service_records (service_id) ON DELETE CASCADE ON UPDATE CASCADE,
    INDEX idx_followups_sale (sale_id),
    INDEX idx_followups_service (service_id)
) ENGINE=InnoDB;

-- payments.service_id can only be linked now that service_records exists
ALTER TABLE payments
    ADD CONSTRAINT fk_payments_service FOREIGN KEY (service_id)
        REFERENCES service_records (service_id) ON DELETE CASCADE ON UPDATE CASCADE;

-- =====================================================================
--  SAMPLE DATA
--  Dates are relative to today so the dashboard charts always show data.
-- =====================================================================

INSERT INTO users (username, password_hash, full_name) VALUES
('admin', 'pbkdf2:sha256:1000000$FO57WTig063HNwU1$92f547382c580bb28dc26c428a1a6bbf1a0a3264b5f8e7fac9e87688269f8583', 'HRS Administrator');

INSERT INTO suppliers (supplier_name, contact_number, email, address, products_supplied) VALUES
('Sri Balaji Oil Distributors', '9840012345', 'sales@balajioils.in', '14 Mount Road, Chennai, Tamil Nadu', 'Castrol engine oils, gear oils'),
('Deccan Lubes Pvt Ltd', '9845098450', 'orders@deccanlubes.in', '22 Peenya Industrial Area, Bengaluru, Karnataka', 'Shell and Mobil engine oils'),
('Kaveri Petro Traders', '9443321567', 'kaveripetro@gmail.com', '8 Salem Main Road, Erode, Tamil Nadu', 'Servo, HP and Gulf lubricants, grease'),
('Malabar Auto Agencies', '9447011223', NULL, '5 Bypass Road, Kozhikode, Kerala', 'Coolants, brake fluids, hydraulic oils');

INSERT INTO customers (customer_name, phone, email, address) VALUES
('Ramesh Kumar', '9876543210', 'ramesh.kumar@gmail.com', '12 Gandhi Street, Coimbatore, Tamil Nadu'),
('Sri Murugan Transports', '9842211334', 'accounts@srimurugantransports.in', '45 Avinashi Road, Tiruppur, Tamil Nadu'),
('Anitha Auto Garage', '9790045678', 'anithagarage@gmail.com', '7 Bharathi Nagar, Erode, Tamil Nadu'),
('Suresh Babu', '9952288776', NULL, '3 Kamarajar Salai, Madurai, Tamil Nadu'),
('Lakshmi Travels', '9443098765', 'lakshmitravels@yahoo.in', '18 Trichy Road, Salem, Tamil Nadu'),
('Mohammed Irfan', '9600123987', 'irfan.m@gmail.com', '21 Mosque Street, Vellore, Tamil Nadu');

-- quantity = stock remaining after the sample sales below
INSERT INTO products (product_name, brand, category, quantity, purchase_price, selling_price, low_stock_threshold, supplier_id) VALUES
('GTX 20W-50 Engine Oil 1L', 'Castrol', 'Engine Oil', 53, 330.00, 410.00, 10, 1),
('Activ 4T 20W-40 900ml', 'Castrol', 'Bike Engine Oil', 57, 300.00, 372.00, 15, 1),
('Helix HX7 10W-40 1L', 'Shell', 'Engine Oil', 30, 470.00, 585.00, 10, 2),
('Mobil 1 5W-30 Fully Synthetic 1L', 'Mobil', 'Engine Oil', 11, 920.00, 1150.00, 8, 2),
('Servo Pride 15W-40 5L', 'Servo', 'Diesel Engine Oil', 16, 1450.00, 1790.00, 6, 3),
('Milcy Turbo 15W-40 7.5L', 'HP', 'Diesel Engine Oil', 7, 2150.00, 2620.00, 5, 3),
('Gulf Pride 4T Plus 20W-40 1L', 'Gulf', 'Bike Engine Oil', 30, 290.00, 360.00, 12, 3),
('EP 90 Gear Oil 1L', 'Castrol', 'Gear Oil', 25, 260.00, 335.00, 10, 1),
('Servo System 68 Hydraulic Oil 5L', 'Servo', 'Hydraulic Oil', 9, 980.00, 1240.00, 5, 4),
('AP3 Multipurpose Grease 1kg', 'HP', 'Grease', 14, 240.00, 310.00, 8, 3),
('Radicool Coolant 1L', 'Castrol', 'Coolant', 4, 210.00, 275.00, 10, 4),
('DOT 4 Brake Fluid 500ml', 'Shell', 'Brake Fluid', 16, 190.00, 250.00, 6, 4);

INSERT INTO sales (invoice_number, customer_id, sale_date, subtotal, discount_percent, discount_amount, gst_percent, gst_amount, total_amount, amount_paid, payment_status, created_by) VALUES
('HRS-INV-00001', 2, DATE_SUB(NOW(), INTERVAL 58 DAY), 13330.00, 5.00, 666.50, 18.00, 2279.43, 14942.93, 14942.93, 'Paid', 1),
('HRS-INV-00002', 1, DATE_SUB(NOW(), INTERVAL 47 DAY), 1505.00, 0.00, 0.00, 18.00, 270.90, 1775.90, 1775.90, 'Paid', 1),
('HRS-INV-00003', 3, DATE_SUB(NOW(), INTERVAL 39 DAY), 9404.00, 5.00, 470.20, 18.00, 1608.08, 10541.88, 10541.88, 'Paid', 1),
('HRS-INV-00004', NULL, DATE_SUB(NOW(), INTERVAL 31 DAY), 622.00, 0.00, 0.00, 18.00, 111.96, 733.96, 733.96, 'Paid', 1),
('HRS-INV-00005', 5, DATE_SUB(NOW(), INTERVAL 24 DAY), 6635.00, 0.00, 0.00, 18.00, 1194.30, 7829.30, 7829.30, 'Paid', 1),
('HRS-INV-00006', 2, DATE_SUB(NOW(), INTERVAL 16 DAY), 12670.00, 5.00, 633.50, 18.00, 2166.57, 14203.07, 8000.00, 'Partial', 1),
('HRS-INV-00007', 4, DATE_SUB(NOW(), INTERVAL 9 DAY), 1155.00, 0.00, 0.00, 18.00, 207.90, 1362.90, 1362.90, 'Paid', 1),
('HRS-INV-00008', 3, DATE_SUB(NOW(), INTERVAL 6 DAY), 7840.00, 5.00, 392.00, 18.00, 1340.64, 8788.64, 4000.00, 'Partial', 1),
('HRS-INV-00009', 6, DATE_SUB(NOW(), INTERVAL 4 DAY), 1400.00, 0.00, 0.00, 18.00, 252.00, 1652.00, 1652.00, 'Paid', 1),
('HRS-INV-00010', 5, DATE_SUB(NOW(), INTERVAL 2 DAY), 2890.00, 0.00, 0.00, 18.00, 520.20, 3410.20, 0.00, 'Pending', 1),
('HRS-INV-00011', 1, DATE_SUB(NOW(), INTERVAL 1 DAY), 1130.00, 0.00, 0.00, 18.00, 203.40, 1333.40, 1333.40, 'Paid', 1),
('HRS-INV-00012', NULL, NOW(), 720.00, 0.00, 0.00, 18.00, 129.60, 849.60, 849.60, 'Paid', 1);

INSERT INTO sale_items (sale_id, product_id, quantity, unit_price, line_total) VALUES
(1, 5, 4, 1790.00, 7160.00),
(1, 6, 2, 2620.00, 5240.00),
(1, 10, 3, 310.00, 930.00),
(2, 1, 3, 410.00, 1230.00),
(2, 11, 1, 275.00, 275.00),
(3, 2, 12, 372.00, 4464.00),
(3, 7, 10, 360.00, 3600.00),
(3, 8, 4, 335.00, 1340.00),
(4, 2, 1, 372.00, 372.00),
(4, 12, 1, 250.00, 250.00),
(5, 3, 6, 585.00, 3510.00),
(5, 4, 2, 1150.00, 2300.00),
(5, 11, 3, 275.00, 825.00),
(6, 5, 5, 1790.00, 8950.00),
(6, 9, 3, 1240.00, 3720.00),
(7, 1, 2, 410.00, 820.00),
(7, 8, 1, 335.00, 335.00),
(8, 2, 10, 372.00, 3720.00),
(8, 7, 8, 360.00, 2880.00),
(8, 10, 4, 310.00, 1240.00),
(9, 4, 1, 1150.00, 1150.00),
(9, 12, 1, 250.00, 250.00),
(10, 3, 4, 585.00, 2340.00),
(10, 11, 2, 275.00, 550.00),
(11, 1, 2, 410.00, 820.00),
(11, 10, 1, 310.00, 310.00),
(12, 7, 2, 360.00, 720.00);

INSERT INTO payments (sale_id, amount, payment_method, payment_date, reference_no, notes) VALUES
(1, 14942.93, 'Bank Transfer', DATE_SUB(NOW(), INTERVAL 58 DAY), 'NEFT-SBIN0045211', NULL),
(2, 1775.90, 'Cash', DATE_SUB(NOW(), INTERVAL 47 DAY), NULL, NULL),
(3, 10541.88, 'UPI', DATE_SUB(NOW(), INTERVAL 39 DAY), 'UPI-411209873345', NULL),
(4, 733.96, 'Cash', DATE_SUB(NOW(), INTERVAL 31 DAY), NULL, NULL),
(5, 7829.30, 'UPI', DATE_SUB(NOW(), INTERVAL 24 DAY), 'UPI-420871236690', NULL),
(6, 8000.00, 'Bank Transfer', DATE_SUB(NOW(), INTERVAL 16 DAY), 'NEFT-SBIN0051877', NULL),
(7, 1362.90, 'Cash', DATE_SUB(NOW(), INTERVAL 9 DAY), NULL, NULL),
(8, 4000.00, 'UPI', DATE_SUB(NOW(), INTERVAL 6 DAY), 'UPI-431556120087', NULL),
(9, 1652.00, 'UPI', DATE_SUB(NOW(), INTERVAL 4 DAY), 'UPI-433098411276', NULL),
(11, 1333.40, 'Cash', DATE_SUB(NOW(), INTERVAL 1 DAY), NULL, NULL),
(12, 849.60, 'Cash', NOW(), NULL, NULL);

INSERT INTO service_records (service_number, customer_id, customer_name, contact_number, vehicle_number, vehicle_model, service_type, odometer_km, service_date, next_service_date, service_description, other_parts, parts_total, labour_charge, gst_percent, gst_amount, total_cost, amount_paid, payment_status) VALUES
('HRS-SRV-00001', 1, 'Ramesh Kumar', '9876543210', 'TN 37 CK 4521', 'Maruti Swift Dzire', 'Oil Change', 42150, DATE_SUB(CURDATE(), INTERVAL 45 DAY), DATE_ADD(CURDATE(), INTERVAL 45 DAY), 'Engine oil change, oil filter replacement, coolant top-up and general check-up.', 'Oil filter (Bosch)', 1505.00, 450.00, 18.00, 351.90, 2306.90, 2306.90, 'Paid'),
('HRS-SRV-00002', 2, 'Sri Murugan Transports', '9842211334', 'TN 39 BZ 8890', 'Tata 1109 Truck', 'General Service', 186400, DATE_SUB(CURDATE(), INTERVAL 30 DAY), DATE_ADD(CURDATE(), INTERVAL -5 DAY), 'Full engine oil service, chassis greasing and air filter cleaning.', NULL, 3890.00, 900.00, 18.00, 862.20, 5652.20, 5652.20, 'Paid'),
('HRS-SRV-00003', NULL, 'Karthik Raja', '9003456712', 'TN 66 AF 1023', 'Honda Activa 6G', 'Oil Change', 18320, DATE_SUB(CURDATE(), INTERVAL 12 DAY), DATE_ADD(CURDATE(), INTERVAL 3 DAY), 'Engine oil change and brake adjustment.', NULL, 372.00, 150.00, 18.00, 93.96, 615.96, 615.96, 'Paid'),
('HRS-SRV-00004', 5, 'Lakshmi Travels', '9443098765', 'TN 30 BX 7764', 'Toyota Innova Crysta', 'General Service', 98760, DATE_SUB(CURDATE(), INTERVAL 5 DAY), DATE_ADD(CURDATE(), INTERVAL 115 DAY), 'Periodic service: oil and filter change, brake fluid replacement, wheel alignment check.', 'Oil filter, air filter', 3760.00, 1200.00, 18.00, 892.80, 5852.80, 3000.00, 'Partial'),
('HRS-SRV-00005', 1, 'Ramesh Kumar', '9876543210', 'TN 37 CK 4521', 'Maruti Swift Dzire', 'Gear Oil Change', 43010, DATE_SUB(CURDATE(), INTERVAL 1 DAY), NULL, 'Gear oil replacement and clutch cable adjustment.', NULL, 670.00, 400.00, 18.00, 192.60, 1262.60, 0.00, 'Pending');

INSERT INTO service_items (service_id, product_id, quantity, unit_price, line_total) VALUES
(1, 1, 3, 410.00, 1230.00),
(1, 11, 1, 275.00, 275.00),
(2, 5, 2, 1790.00, 3580.00),
(2, 10, 1, 310.00, 310.00),
(3, 2, 1, 372.00, 372.00),
(4, 3, 6, 585.00, 3510.00),
(4, 12, 1, 250.00, 250.00),
(5, 8, 2, 335.00, 670.00);

-- stock used in the sample service jobs above
UPDATE products SET quantity = quantity - 3 WHERE product_id = 1;
UPDATE products SET quantity = quantity - 1 WHERE product_id = 2;
UPDATE products SET quantity = quantity - 6 WHERE product_id = 3;
UPDATE products SET quantity = quantity - 2 WHERE product_id = 5;
UPDATE products SET quantity = quantity - 2 WHERE product_id = 8;
UPDATE products SET quantity = quantity - 1 WHERE product_id = 10;
UPDATE products SET quantity = quantity - 1 WHERE product_id = 11;
UPDATE products SET quantity = quantity - 1 WHERE product_id = 12;

INSERT INTO payments (service_id, amount, payment_method, payment_date, reference_no, notes) VALUES
(1, 2306.90, 'Cash', DATE_SUB(NOW(), INTERVAL 45 DAY), NULL, 'Paid at service'),
(2, 5652.20, 'Bank Transfer', DATE_SUB(NOW(), INTERVAL 30 DAY), 'NEFT-SBIN0048120', 'Paid at service'),
(3, 615.96, 'UPI', DATE_SUB(NOW(), INTERVAL 12 DAY), 'UPI-428810034571', 'Paid at service'),
(4, 3000.00, 'UPI', DATE_SUB(NOW(), INTERVAL 5 DAY), 'UPI-432290817345', 'Paid at service');

-- promised payment dates for the sample bills that still have money due
UPDATE sales SET promised_date = DATE_ADD(CURDATE(), INTERVAL 2 DAY), promise_note = 'Will pay after collecting freight dues' WHERE invoice_number = 'HRS-INV-00006';
UPDATE sales SET promised_date = DATE_SUB(CURDATE(), INTERVAL 1 DAY), promise_note = 'Said end of week' WHERE invoice_number = 'HRS-INV-00008';
UPDATE sales SET promised_date = DATE_ADD(CURDATE(), INTERVAL 6 DAY) WHERE invoice_number = 'HRS-INV-00010';
UPDATE service_records SET promised_date = DATE_ADD(CURDATE(), INTERVAL 1 DAY), promise_note = 'Balance on next visit' WHERE service_number = 'HRS-SRV-00004';
UPDATE service_records SET promised_date = DATE_ADD(CURDATE(), INTERVAL 10 DAY) WHERE service_number = 'HRS-SRV-00005';

-- Sample reminder history for the overdue invoice HRS-INV-00008
INSERT INTO bill_followups (sale_id, kind, message, new_promised_date, created_at)
SELECT sale_id, 'Reminder', 'Dear customer, this is a gentle reminder from HRS Lubricants about the pending balance on bill HRS-INV-00008. Thank you.', NULL, DATE_SUB(NOW(), INTERVAL 5 DAY)
FROM sales WHERE invoice_number = 'HRS-INV-00008';
INSERT INTO bill_followups (sale_id, kind, message, new_promised_date, created_at)
SELECT sale_id, 'Reply', 'Replied on WhatsApp: will pay by end of the week.', DATE_SUB(CURDATE(), INTERVAL 1 DAY), DATE_SUB(NOW(), INTERVAL 4 DAY)
FROM sales WHERE invoice_number = 'HRS-INV-00008';

-- Done. Log in with  admin / admin123
