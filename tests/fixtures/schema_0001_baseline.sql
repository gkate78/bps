-- The schema of a real BPS database at 0001_baseline (2026-11-29, just before the first Alembic revision),
-- tables and indexes only, no rows. Used to check that an old database, once upgraded, matches the models.

CREATE TABLE auth_event_logs (
	id INTEGER NOT NULL, 
	user_id INTEGER, 
	phone VARCHAR(20), 
	event_type VARCHAR(64) NOT NULL, 
	status VARCHAR(32) NOT NULL, 
	detail VARCHAR(255), 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES user_accounts (id)
);

CREATE TABLE bill_payments (
	id INTEGER NOT NULL, 
	record_id INTEGER NOT NULL, 
	paid_on DATE NOT NULL, 
	paid_at DATETIME NOT NULL, 
	amount FLOAT NOT NULL, 
	reference VARCHAR(120), 
	channel VARCHAR(32), 
	created_by_user_id INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(record_id) REFERENCES bill_records (id)
);

CREATE TABLE bill_record_import_raw (
	id INTEGER NOT NULL, 
	import_batch_id VARCHAR(40) NOT NULL, 
	row_number INTEGER NOT NULL, 
	source_filename VARCHAR(255), 
	imported_by_user_id INTEGER, 
	ingest_status VARCHAR(16) NOT NULL, 
	ingest_note VARCHAR(255), 
	raw_row_json VARCHAR NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE bill_records (
	id INTEGER NOT NULL, 
	txn_datetime DATETIME NOT NULL, 
	txn_date DATE NOT NULL, 
	account VARCHAR(64) NOT NULL, 
	biller VARCHAR(120) NOT NULL, 
	customer_name VARCHAR(160) NOT NULL, 
	cp_number VARCHAR(32) NOT NULL, 
	bill_amt FLOAT NOT NULL, 
	amt2 FLOAT NOT NULL, 
	late_charge FLOAT NOT NULL, 
	charge FLOAT NOT NULL, 
	total FLOAT NOT NULL, 
	cash FLOAT NOT NULL, 
	change_amt FLOAT NOT NULL, 
	due_date DATE, 
	notes VARCHAR(500), 
	reference VARCHAR(120), 
	confirmation_reference VARCHAR(120), 
	payment_reference VARCHAR(120), 
	payment_method VARCHAR(32), 
	payment_channel VARCHAR(32), 
	processed_by_user_id INTEGER, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, amount_review TEXT, created_by_user_id INTEGER, settled_at DATETIME, personal VARCHAR(8), statement_amt FLOAT, 
	PRIMARY KEY (id)
);

CREATE TABLE biller_rules (
	id INTEGER NOT NULL, 
	biller VARCHAR(120) NOT NULL, 
	service_charge FLOAT NOT NULL, 
	system_charge_cash FLOAT NOT NULL, 
	system_charge_gcash FLOAT NOT NULL, 
	system_charge_maya FLOAT NOT NULL, 
	system_charge_bayad FLOAT NOT NULL, 
	system_charge_bpi_cc FLOAT NOT NULL, 
	system_charge_bpi FLOAT NOT NULL, 
	late_charge FLOAT NOT NULL, 
	account_digits INTEGER, 
	is_active BOOLEAN NOT NULL, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, account_format VARCHAR(16) NOT NULL DEFAULT 'NUMERIC', late_charge_rate FLOAT NOT NULL DEFAULT 0, category VARCHAR(30) NOT NULL DEFAULT '', bayad_fee FLOAT NOT NULL DEFAULT 0, 
	PRIMARY KEY (id)
);

CREATE TABLE business_profiles (
	id INTEGER NOT NULL, 
	admin_user_id INTEGER NOT NULL, 
	business_name VARCHAR(160) NOT NULL, 
	business_address VARCHAR(255) NOT NULL, 
	business_phone VARCHAR(40), 
	business_email VARCHAR(120), 
	tin_number VARCHAR(64), 
	receipt_footer VARCHAR(255), 
	receipt_show_headings BOOLEAN NOT NULL, 
	receipt_visible_fields VARCHAR(255) NOT NULL, 
	receipt_show_business_name BOOLEAN NOT NULL, 
	receipt_show_business_address BOOLEAN NOT NULL, 
	receipt_show_business_phone BOOLEAN NOT NULL, 
	receipt_show_business_email BOOLEAN NOT NULL, 
	receipt_show_business_tin BOOLEAN NOT NULL, 
	receipt_show_footer BOOLEAN NOT NULL, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE customer_accounts (
	id INTEGER NOT NULL, 
	account VARCHAR(64) NOT NULL, 
	biller VARCHAR(120) NOT NULL, 
	customer_name VARCHAR(160) NOT NULL, 
	phone VARCHAR(11) NOT NULL, 
	user_id INTEGER, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES user_accounts (id)
);

CREATE TABLE payment_channel_entries (
	id INTEGER NOT NULL, 
	channel_id INTEGER NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	amount FLOAT NOT NULL, 
	entry_at DATETIME NOT NULL, 
	note VARCHAR(200), 
	created_by_user_id INTEGER, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(channel_id) REFERENCES payment_channels (id)
);

CREATE TABLE payment_channels (
	id INTEGER NOT NULL, 
	code VARCHAR(32) NOT NULL, 
	name VARCHAR(60) NOT NULL, 
	fee FLOAT NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, starting_balance FLOAT, balance_since DATETIME, 
	PRIMARY KEY (id)
);

CREATE TABLE pos_audit_log (
	id INTEGER NOT NULL, 
	entity VARCHAR(40) NOT NULL, 
	entity_id INTEGER, 
	action VARCHAR(40) NOT NULL, 
	detail_json VARCHAR, 
	user_id INTEGER, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE pos_cash_movements (
	id INTEGER NOT NULL, 
	day DATE NOT NULL, 
	kind VARCHAR(12) NOT NULL, 
	wallet_id INTEGER, 
	wallet_name VARCHAR(60), 
	amount_cents INTEGER NOT NULL, 
	reason VARCHAR(160) NOT NULL, 
	user_id INTEGER NOT NULL, 
	status VARCHAR(12) NOT NULL, 
	voided_by_user_id INTEGER, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE pos_day_closes (
	id INTEGER NOT NULL, 
	day DATE NOT NULL, 
	opening_cash_cents INTEGER NOT NULL, 
	counted_cash_cents INTEGER, 
	expected_cash_cents INTEGER NOT NULL, 
	notes VARCHAR(500), 
	closed_by_user_id INTEGER, 
	closed_at DATETIME, 
	PRIMARY KEY (id)
);

CREATE TABLE pos_day_wallets (
	id INTEGER NOT NULL, 
	day DATE NOT NULL, 
	wallet_id INTEGER NOT NULL, 
	opening_cents INTEGER NOT NULL, 
	counted_cents INTEGER, 
	expected_cents INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (day, wallet_id)
);

CREATE TABLE pos_drafts (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	kind VARCHAR(10) NOT NULL, 
	label VARCHAR(160) NOT NULL, 
	summary VARCHAR(300) NOT NULL, 
	total_cents INTEGER NOT NULL, 
	data_json VARCHAR NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE pos_drawer_handovers (
	id INTEGER NOT NULL, 
	day DATE NOT NULL, 
	handed_at DATETIME NOT NULL, 
	user_id INTEGER NOT NULL, 
	counted_cash_cents INTEGER NOT NULL, 
	expected_cash_cents INTEGER NOT NULL, 
	wallet_counts VARCHAR(1000) NOT NULL, 
	notes VARCHAR(500), 
	status VARCHAR(12) NOT NULL, 
	voided_by_user_id INTEGER, 
	PRIMARY KEY (id)
);

CREATE TABLE pos_fee_brackets (
	id INTEGER NOT NULL, 
	min_cents INTEGER NOT NULL, 
	max_cents INTEGER NOT NULL, 
	fee_cents INTEGER NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE pos_item_materials (
	id INTEGER NOT NULL, 
	service_item_id INTEGER NOT NULL, 
	material_id INTEGER NOT NULL, 
	qty_per_unit FLOAT NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(service_item_id) REFERENCES pos_service_items (id), 
	FOREIGN KEY(material_id) REFERENCES pos_materials (id)
);

CREATE TABLE pos_materials (
	id INTEGER NOT NULL, 
	name VARCHAR(80) NOT NULL, 
	unit VARCHAR(20) NOT NULL, 
	stock_qty FLOAT NOT NULL, 
	low_stock_at FLOAT NOT NULL, 
	avg_cost FLOAT NOT NULL, 
	counted_at DATETIME, 
	sort_order INTEGER NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (name)
);

CREATE TABLE pos_networks (
	id INTEGER NOT NULL, 
	name VARCHAR(40) NOT NULL, 
	sort_order INTEGER NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (name)
);

CREATE TABLE pos_parked_txns (
	id INTEGER NOT NULL, 
	kind VARCHAR(10) NOT NULL, 
	label VARCHAR(160) NOT NULL, 
	summary VARCHAR(300) NOT NULL, 
	total_cents INTEGER NOT NULL, 
	data_json VARCHAR NOT NULL, 
	parked_by_user_id INTEGER, 
	parked_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE pos_sale_bills (
	id INTEGER NOT NULL, 
	sale_id INTEGER NOT NULL, 
	bill_record_id INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(sale_id) REFERENCES pos_sales (id)
);

CREATE TABLE pos_sale_lines (
	id INTEGER NOT NULL, 
	sale_id INTEGER NOT NULL, 
	kind VARCHAR(12) NOT NULL, 
	service_id INTEGER, 
	service_name VARCHAR(60) NOT NULL, 
	description VARCHAR(160), 
	qty INTEGER NOT NULL, 
	unit_price_cents INTEGER NOT NULL, 
	line_total_cents INTEGER NOT NULL, 
	network_id INTEGER, 
	network_name VARCHAR(40), 
	wallet_id INTEGER, 
	wallet_name VARCHAR(60), 
	mobile_no VARCHAR(11), 
	is_promo BOOLEAN NOT NULL, 
	load_cents INTEGER NOT NULL, 
	fee_cents INTEGER NOT NULL, 
	reference VARCHAR(60), wallet_cost_cents INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(sale_id) REFERENCES pos_sales (id)
);

CREATE TABLE pos_sale_payments (
	id INTEGER NOT NULL, 
	payment_no VARCHAR(20), 
	sale_id INTEGER NOT NULL, 
	cashier_user_id INTEGER NOT NULL, 
	amount_cents INTEGER NOT NULL, 
	payment_method VARCHAR(10) NOT NULL, 
	pay_wallet_id INTEGER, 
	pay_wallet_name VARCHAR(60), 
	payment_reference VARCHAR(60), 
	cash_cents INTEGER NOT NULL, 
	change_cents INTEGER NOT NULL, 
	balance_after_cents INTEGER NOT NULL, 
	status VARCHAR(12) NOT NULL, 
	void_reason VARCHAR(255), 
	voided_by_user_id INTEGER, 
	voided_at DATETIME, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(sale_id) REFERENCES pos_sales (id)
);

CREATE TABLE pos_sales (
	id INTEGER NOT NULL, 
	sale_no VARCHAR(20), 
	cashier_user_id INTEGER NOT NULL, 
	customer_name VARCHAR(160), 
	customer_phone VARCHAR(11), 
	bir_invoice_no VARCHAR(40), 
	total_cents INTEGER NOT NULL, 
	payment_method VARCHAR(10) NOT NULL, 
	pay_wallet_id INTEGER, 
	pay_wallet_name VARCHAR(60), 
	payment_reference VARCHAR(60), 
	cash_cents INTEGER NOT NULL, 
	change_cents INTEGER NOT NULL, 
	checkout_paid_cents INTEGER NOT NULL, 
	amount_paid_cents INTEGER NOT NULL, 
	is_job_order BOOLEAN NOT NULL, 
	job_status VARCHAR(12), 
	promised_date DATE, 
	completed_at DATETIME, 
	status VARCHAR(12) NOT NULL, 
	void_reason VARCHAR(255), 
	voided_by_user_id INTEGER, 
	voided_at DATETIME, 
	created_at DATETIME NOT NULL, personal VARCHAR(8), split_wallet_id INTEGER, split_wallet_name VARCHAR(60), split_reference VARCHAR(60), split_cents INTEGER NOT NULL DEFAULT 0, rounding_cents INTEGER NOT NULL DEFAULT 0, 
	PRIMARY KEY (id)
);

CREATE TABLE pos_service_items (
	id INTEGER NOT NULL, 
	service_id INTEGER NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	price_cents INTEGER NOT NULL, 
	sort_order INTEGER NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(service_id) REFERENCES pos_services (id)
);

CREATE TABLE pos_services (
	id INTEGER NOT NULL, 
	name VARCHAR(60) NOT NULL, 
	sort_order INTEGER NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (name)
);

CREATE TABLE pos_settings (
	id INTEGER NOT NULL, 
	business_name VARCHAR(160) NOT NULL, 
	business_address VARCHAR(255) NOT NULL, 
	business_phone VARCHAR(40), 
	tin_number VARCHAR(64), 
	receipt_footer VARCHAR(255) NOT NULL, 
	fee_block_cents INTEGER NOT NULL, 
	fee_block_fee_cents INTEGER NOT NULL, 
	load_small_max_cents INTEGER NOT NULL, 
	load_small_fee_cents INTEGER NOT NULL, 
	promo_round_cents INTEGER NOT NULL, 
	default_starting_cash_cents INTEGER NOT NULL, 
	updated_at DATETIME NOT NULL, gsheets_url VARCHAR(500), gsheets_password VARCHAR(64), gsheets_after_eod BOOLEAN NOT NULL DEFAULT 1, gsheets_last_at DATETIME, gsheets_last_result VARCHAR(500), tarp_cost_sqft_cents INTEGER NOT NULL DEFAULT 0, tarp_small_below_sqft FLOAT NOT NULL DEFAULT 0, tarp_small_price_cents INTEGER NOT NULL DEFAULT 0, tarp_small_cost_cents INTEGER NOT NULL DEFAULT 0, tarp_designer_user_id INTEGER, 
	PRIMARY KEY (id)
);

CREATE TABLE pos_stock_moves (
	id INTEGER NOT NULL, 
	material_id INTEGER NOT NULL, 
	kind VARCHAR(12) NOT NULL, 
	qty FLOAT NOT NULL, 
	stock_after FLOAT NOT NULL, 
	cost_cents INTEGER NOT NULL, 
	sale_id INTEGER, 
	sale_line_id INTEGER, 
	service_id INTEGER, 
	supplier VARCHAR(80), 
	note VARCHAR(160), 
	user_id INTEGER, 
	created_at DATETIME NOT NULL, reason VARCHAR(20), 
	PRIMARY KEY (id), 
	FOREIGN KEY(material_id) REFERENCES pos_materials (id)
);

CREATE TABLE pos_tarp_jobs (
	id INTEGER NOT NULL, 
	sale_id INTEGER NOT NULL, 
	designer_user_id INTEGER, 
	status VARCHAR(12) NOT NULL, 
	specs VARCHAR(1000), 
	notes VARCHAR(500), 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	claimed_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(sale_id) REFERENCES pos_sales (id)
);

CREATE TABLE pos_wallet_txns (
	id INTEGER NOT NULL, 
	txn_no VARCHAR(20), 
	cashier_user_id INTEGER NOT NULL, 
	kind VARCHAR(10) NOT NULL, 
	wallet_id INTEGER NOT NULL, 
	wallet_name VARCHAR(60) NOT NULL, 
	amount_cents INTEGER NOT NULL, 
	fee_cents INTEGER NOT NULL, 
	fee_mode VARCHAR(14) NOT NULL, 
	collect_cents INTEGER NOT NULL, 
	give_cents INTEGER NOT NULL, 
	tendered_cents INTEGER NOT NULL, 
	change_cents INTEGER NOT NULL, 
	customer_mobile VARCHAR(11) NOT NULL, 
	customer_name VARCHAR(160), 
	reference VARCHAR(60) NOT NULL, 
	status VARCHAR(12) NOT NULL, 
	void_reason VARCHAR(255), 
	voided_by_user_id INTEGER, 
	voided_at DATETIME, 
	created_at DATETIME NOT NULL, personal VARCHAR(8), sale_id INTEGER, 
	PRIMARY KEY (id)
);

CREATE TABLE pos_wallets (
	id INTEGER NOT NULL, 
	name VARCHAR(60) NOT NULL, 
	provider VARCHAR(20) NOT NULL, 
	is_active BOOLEAN NOT NULL, load_discount_bp INTEGER NOT NULL DEFAULT 0, 
	PRIMARY KEY (id), 
	UNIQUE (name)
);

CREATE TABLE record_audit_logs (
	id INTEGER NOT NULL, 
	record_id INTEGER, 
	user_id INTEGER, 
	actor_name VARCHAR(160), 
	actor_role VARCHAR(20), 
	action VARCHAR(32) NOT NULL, 
	channel VARCHAR(32) NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	detail VARCHAR(255), 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES user_accounts (id)
);

CREATE TABLE user_accounts (
	id INTEGER NOT NULL, 
	first_name VARCHAR(80) NOT NULL, 
	last_name VARCHAR(80) NOT NULL, 
	phone VARCHAR(11) NOT NULL, 
	pin_hash VARCHAR(128) NOT NULL, 
	pin_salt VARCHAR(64) NOT NULL, 
	role VARCHAR(20) NOT NULL, 
	otp_code_hash VARCHAR(128), 
	otp_expires_at DATETIME, 
	otp_attempts INTEGER NOT NULL, 
	pin_failed_attempts INTEGER NOT NULL, 
	locked_until DATETIME, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);

CREATE INDEX ix_auth_event_logs_created_at ON auth_event_logs (created_at);

CREATE INDEX ix_auth_event_logs_event_type ON auth_event_logs (event_type);

CREATE INDEX ix_auth_event_logs_phone ON auth_event_logs (phone);

CREATE INDEX ix_auth_event_logs_status ON auth_event_logs (status);

CREATE INDEX ix_auth_event_logs_user_id ON auth_event_logs (user_id);

CREATE INDEX ix_bill_payments_created_by_user_id ON bill_payments (created_by_user_id);

CREATE INDEX ix_bill_payments_paid_at ON bill_payments (paid_at);

CREATE INDEX ix_bill_payments_paid_on ON bill_payments (paid_on);

CREATE INDEX ix_bill_payments_record_id ON bill_payments (record_id);

CREATE INDEX ix_bill_record_import_raw_created_at ON bill_record_import_raw (created_at);

CREATE INDEX ix_bill_record_import_raw_import_batch_id ON bill_record_import_raw (import_batch_id);

CREATE INDEX ix_bill_record_import_raw_imported_by_user_id ON bill_record_import_raw (imported_by_user_id);

CREATE INDEX ix_bill_record_import_raw_ingest_status ON bill_record_import_raw (ingest_status);

CREATE INDEX ix_bill_record_import_raw_row_number ON bill_record_import_raw (row_number);

CREATE INDEX ix_bill_records_account ON bill_records (account);

CREATE INDEX ix_bill_records_biller ON bill_records (biller);

CREATE INDEX ix_bill_records_created_by_user_id ON bill_records(created_by_user_id);

CREATE INDEX ix_bill_records_customer_name ON bill_records (customer_name);

CREATE INDEX ix_bill_records_due_date ON bill_records (due_date);

CREATE INDEX ix_bill_records_payment_channel ON bill_records (payment_channel);

CREATE INDEX ix_bill_records_processed_by_user_id ON bill_records (processed_by_user_id);

CREATE INDEX ix_bill_records_settled_at ON bill_records(settled_at);

CREATE INDEX ix_bill_records_txn_date ON bill_records (txn_date);

CREATE INDEX ix_bill_records_txn_datetime ON bill_records (txn_datetime);

CREATE UNIQUE INDEX ix_biller_rules_biller ON biller_rules (biller);

CREATE INDEX ix_biller_rules_is_active ON biller_rules (is_active);

CREATE UNIQUE INDEX ix_business_profiles_admin_user_id ON business_profiles (admin_user_id);

CREATE UNIQUE INDEX ix_customer_accounts_account ON customer_accounts (account);

CREATE INDEX ix_customer_accounts_biller ON customer_accounts (biller);

CREATE INDEX ix_customer_accounts_customer_name ON customer_accounts (customer_name);

CREATE INDEX ix_customer_accounts_phone ON customer_accounts (phone);

CREATE INDEX ix_customer_accounts_user_id ON customer_accounts (user_id);

CREATE INDEX ix_payment_channel_entries_channel_id ON payment_channel_entries (channel_id);

CREATE UNIQUE INDEX ix_payment_channels_code ON payment_channels (code);

CREATE INDEX ix_pos_audit_log_created_at ON pos_audit_log (created_at);

CREATE INDEX ix_pos_audit_log_entity ON pos_audit_log (entity);

CREATE INDEX ix_pos_audit_log_entity_id ON pos_audit_log (entity_id);

CREATE INDEX ix_pos_audit_log_user_id ON pos_audit_log (user_id);

CREATE INDEX ix_pos_cash_movements_day ON pos_cash_movements (day);

CREATE INDEX ix_pos_cash_movements_user_id ON pos_cash_movements (user_id);

CREATE UNIQUE INDEX ix_pos_day_closes_day ON pos_day_closes (day);

CREATE INDEX ix_pos_day_wallets_day ON pos_day_wallets (day);

CREATE INDEX ix_pos_day_wallets_wallet_id ON pos_day_wallets (wallet_id);

CREATE INDEX ix_pos_drafts_user_id ON pos_drafts (user_id);

CREATE INDEX ix_pos_drawer_handovers_day ON pos_drawer_handovers (day);

CREATE INDEX ix_pos_drawer_handovers_user_id ON pos_drawer_handovers (user_id);

CREATE INDEX ix_pos_item_materials_material_id ON pos_item_materials (material_id);

CREATE INDEX ix_pos_item_materials_service_item_id ON pos_item_materials (service_item_id);

CREATE INDEX ix_pos_parked_txns_parked_at ON pos_parked_txns (parked_at);

CREATE INDEX ix_pos_sale_bills_bill_record_id ON pos_sale_bills (bill_record_id);

CREATE INDEX ix_pos_sale_bills_sale_id ON pos_sale_bills (sale_id);

CREATE INDEX ix_pos_sale_lines_sale_id ON pos_sale_lines (sale_id);

CREATE INDEX ix_pos_sale_lines_service_id ON pos_sale_lines (service_id);

CREATE INDEX ix_pos_sale_lines_wallet_id ON pos_sale_lines (wallet_id);

CREATE INDEX ix_pos_sale_payments_cashier_user_id ON pos_sale_payments (cashier_user_id);

CREATE INDEX ix_pos_sale_payments_created_at ON pos_sale_payments (created_at);

CREATE UNIQUE INDEX ix_pos_sale_payments_payment_no ON pos_sale_payments (payment_no);

CREATE INDEX ix_pos_sale_payments_payment_reference ON pos_sale_payments (payment_reference);

CREATE INDEX ix_pos_sale_payments_sale_id ON pos_sale_payments (sale_id);

CREATE INDEX ix_pos_sale_payments_status ON pos_sale_payments (status);

CREATE INDEX ix_pos_sales_bir_invoice_no ON pos_sales (bir_invoice_no);

CREATE INDEX ix_pos_sales_cashier_user_id ON pos_sales (cashier_user_id);

CREATE INDEX ix_pos_sales_created_at ON pos_sales (created_at);

CREATE INDEX ix_pos_sales_is_job_order ON pos_sales (is_job_order);

CREATE INDEX ix_pos_sales_job_status ON pos_sales (job_status);

CREATE INDEX ix_pos_sales_pay_wallet_id ON pos_sales (pay_wallet_id);

CREATE INDEX ix_pos_sales_payment_method ON pos_sales (payment_method);

CREATE INDEX ix_pos_sales_payment_reference ON pos_sales (payment_reference);

CREATE UNIQUE INDEX ix_pos_sales_sale_no ON pos_sales (sale_no);

CREATE INDEX ix_pos_sales_status ON pos_sales (status);

CREATE INDEX ix_pos_service_items_service_id ON pos_service_items (service_id);

CREATE INDEX ix_pos_stock_moves_created_at ON pos_stock_moves (created_at);

CREATE INDEX ix_pos_stock_moves_kind ON pos_stock_moves (kind);

CREATE INDEX ix_pos_stock_moves_material_id ON pos_stock_moves (material_id);

CREATE INDEX ix_pos_stock_moves_sale_id ON pos_stock_moves (sale_id);

CREATE INDEX ix_pos_tarp_jobs_designer_user_id ON pos_tarp_jobs (designer_user_id);

CREATE UNIQUE INDEX ix_pos_tarp_jobs_sale_id ON pos_tarp_jobs (sale_id);

CREATE INDEX ix_pos_tarp_jobs_status ON pos_tarp_jobs (status);

CREATE INDEX ix_pos_wallet_txns_cashier_user_id ON pos_wallet_txns (cashier_user_id);

CREATE INDEX ix_pos_wallet_txns_created_at ON pos_wallet_txns (created_at);

CREATE INDEX ix_pos_wallet_txns_customer_mobile ON pos_wallet_txns (customer_mobile);

CREATE INDEX ix_pos_wallet_txns_kind ON pos_wallet_txns (kind);

CREATE INDEX ix_pos_wallet_txns_reference ON pos_wallet_txns (reference);

CREATE INDEX ix_pos_wallet_txns_status ON pos_wallet_txns (status);

CREATE UNIQUE INDEX ix_pos_wallet_txns_txn_no ON pos_wallet_txns (txn_no);

CREATE INDEX ix_pos_wallet_txns_wallet_id ON pos_wallet_txns (wallet_id);

CREATE INDEX ix_record_audit_logs_action ON record_audit_logs (action);

CREATE INDEX ix_record_audit_logs_actor_role ON record_audit_logs (actor_role);

CREATE INDEX ix_record_audit_logs_channel ON record_audit_logs (channel);

CREATE INDEX ix_record_audit_logs_created_at ON record_audit_logs (created_at);

CREATE INDEX ix_record_audit_logs_record_id ON record_audit_logs (record_id);

CREATE INDEX ix_record_audit_logs_status ON record_audit_logs (status);

CREATE INDEX ix_record_audit_logs_user_id ON record_audit_logs (user_id);

CREATE UNIQUE INDEX ix_user_accounts_phone ON user_accounts (phone);

CREATE INDEX ix_user_accounts_role ON user_accounts (role);

CREATE UNIQUE INDEX uq_customer_account ON customer_accounts(account);

