-- ============================================================================
-- CrossBorder AI Hub · MySQL 业务主库（权威来源）
-- 生成脚本：backend/scripts/gen_split_ddl.py（表归属见 backend/app/infrastructure/database/table_ownership.py）
-- 生成时间：2026-11-18
-- 目标引擎：MySQL 8.0（InnoDB / utf8mb4）
-- 表数量：129
--
-- 业务写入先落 MySQL；分析库通过 Outbox/ETL 同步，不在此处出现
-- ============================================================================

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;


-- ---------------------------------------------------------------- 用户与权限
-- organizations
CREATE TABLE `organizations` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `name` VARCHAR(200) NOT NULL,
  `code` VARCHAR(100) NOT NULL,
  `is_active` TINYINT(1) NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE UNIQUE INDEX `ix_organizations_code` ON `organizations` (`code`);

-- users
CREATE TABLE `users` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `username` VARCHAR(100) NOT NULL,
  `email` VARCHAR(200),
  `password_hash` VARCHAR(500) NOT NULL,
  `display_name` VARCHAR(200),
  `is_active` TINYINT(1) NOT NULL,
  `last_login_at` DATETIME(6),
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_users_org_username` (`org_id`, `username`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_users_org_id` ON `users` (`org_id`);
CREATE INDEX `ix_users_username` ON `users` (`username`);

-- roles
CREATE TABLE `roles` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT,
  `name` VARCHAR(100) NOT NULL,
  `code` VARCHAR(100) NOT NULL,
  `description` VARCHAR(500),
  `is_system` TINYINT(1) NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_roles_code` ON `roles` (`code`);
CREATE INDEX `ix_roles_org_id` ON `roles` (`org_id`);

-- permissions
CREATE TABLE `permissions` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `code` VARCHAR(200) NOT NULL,
  `name` VARCHAR(200) NOT NULL,
  `resource` VARCHAR(100),
  `action` VARCHAR(50),
  `created_at` DATETIME(6) NOT NULL,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE UNIQUE INDEX `ix_permissions_code` ON `permissions` (`code`);

-- user_roles
CREATE TABLE `user_roles` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `user_id` INT NOT NULL,
  `role_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_user_role` (`user_id`, `role_id`),
  FOREIGN KEY (`role_id`) REFERENCES `roles` (`id`),
  FOREIGN KEY (`user_id`) REFERENCES `users` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_user_roles_role_id` ON `user_roles` (`role_id`);
CREATE INDEX `ix_user_roles_user_id` ON `user_roles` (`user_id`);

-- role_permissions
CREATE TABLE `role_permissions` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `role_id` INT NOT NULL,
  `permission_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_role_permission` (`role_id`, `permission_id`),
  FOREIGN KEY (`role_id`) REFERENCES `roles` (`id`),
  FOREIGN KEY (`permission_id`) REFERENCES `permissions` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_role_permissions_permission_id` ON `role_permissions` (`permission_id`);
CREATE INDEX `ix_role_permissions_role_id` ON `role_permissions` (`role_id`);


-- ---------------------------------------------------------------- 业务操作记录
-- audit_logs
CREATE TABLE `audit_logs` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT,
  `user_id` INT,
  `action` VARCHAR(100) NOT NULL,
  `resource` VARCHAR(200),
  `resource_id` VARCHAR(100),
  `detail` VARCHAR(2000),
  `ip_address` VARCHAR(50),
  `created_at` DATETIME(6) NOT NULL,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_audit_logs_created_at` ON `audit_logs` (`created_at`);
CREATE INDEX `ix_audit_logs_org_id` ON `audit_logs` (`org_id`);
CREATE INDEX `ix_audit_logs_user_id` ON `audit_logs` (`user_id`);

-- login_logs
CREATE TABLE `login_logs` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT,
  `user_id` INT,
  `username` VARCHAR(100),
  `success` TINYINT(1) NOT NULL,
  `ip_address` VARCHAR(50),
  `created_at` DATETIME(6) NOT NULL,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_login_logs_created_at` ON `login_logs` (`created_at`);
CREATE INDEX `ix_login_logs_org_id` ON `login_logs` (`org_id`);
CREATE INDEX `ix_login_logs_user_id` ON `login_logs` (`user_id`);

-- outbox_events
CREATE TABLE `outbox_events` (
  `event_type` VARCHAR(100) NOT NULL,
  `aggregate_type` VARCHAR(100) NOT NULL,
  `aggregate_id` VARCHAR(100) NOT NULL,
  `payload` JSON,
  `status` VARCHAR(30) NOT NULL,
  `attempt_count` INT NOT NULL,
  `max_attempts` INT NOT NULL,
  `next_run_at` DATETIME(6) NOT NULL,
  `last_error` TEXT,
  `idempotency_key` VARCHAR(200) NOT NULL,
  `processed_at` DATETIME(6),
  `duration_ms` INT,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_outbox_events_event_type` ON `outbox_events` (`event_type`);
CREATE INDEX `ix_outbox_org_type` ON `outbox_events` (`org_id`, `event_type`);
CREATE INDEX `ix_outbox_status_next_run` ON `outbox_events` (`status`, `next_run_at`);
CREATE UNIQUE INDEX `uq_outbox_idempotency_key` ON `outbox_events` (`idempotency_key`);

-- outbox_dead_letters
CREATE TABLE `outbox_dead_letters` (
  `event_id` INT NOT NULL,
  `event_type` VARCHAR(100) NOT NULL,
  `payload` JSON,
  `attempt_count` INT NOT NULL,
  `last_error` TEXT,
  `replayed` INT NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_outbox_dead_letters_event_id` ON `outbox_dead_letters` (`event_id`);
CREATE INDEX `ix_outbox_dead_letters_org_id` ON `outbox_dead_letters` (`org_id`);

-- external_connections
CREATE TABLE `external_connections` (
  `name` VARCHAR(200) NOT NULL,
  `connector_type` VARCHAR(100) NOT NULL,
  `status` VARCHAR(50) NOT NULL,
  `config` JSON,
  `last_sync_at` DATETIME(6),
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_external_connections_org_id` ON `external_connections` (`org_id`);

-- external_sync_logs
CREATE TABLE `external_sync_logs` (
  `connection_id` INT NOT NULL,
  `status` VARCHAR(50) NOT NULL,
  `records_fetched` INT NOT NULL,
  `message` TEXT,
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`connection_id`) REFERENCES `external_connections` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_external_sync_logs_connection_id` ON `external_sync_logs` (`connection_id`);
CREATE INDEX `ix_external_sync_logs_org_id` ON `external_sync_logs` (`org_id`);

-- order_sync_logs
CREATE TABLE `order_sync_logs` (
  `source` VARCHAR(50) NOT NULL,
  `store_id` INT,
  `cursor` VARCHAR(200),
  `window_start` DATETIME(6),
  `window_end` DATETIME(6),
  `fetched` INT NOT NULL,
  `inserted` INT NOT NULL,
  `updated` INT NOT NULL,
  `skipped` INT NOT NULL,
  `failed` INT NOT NULL,
  `status` VARCHAR(30) NOT NULL,
  `message` TEXT,
  `data_source` VARCHAR(30) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`store_id`) REFERENCES `stores` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_order_sync_org_created` ON `order_sync_logs` (`org_id`, `created_at`);
CREATE INDEX `ix_order_sync_org_status` ON `order_sync_logs` (`org_id`, `status`);


-- ---------------------------------------------------------------- 商品与主数据
-- platforms
CREATE TABLE `platforms` (
  `name` VARCHAR(100) NOT NULL,
  `code` VARCHAR(50) NOT NULL,
  `is_active` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_platform_org_code` (`org_id`, `code`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_platforms_org_id` ON `platforms` (`org_id`);

-- stores
CREATE TABLE `stores` (
  `platform_id` INT,
  `name` VARCHAR(200) NOT NULL,
  `code` VARCHAR(100) NOT NULL,
  `region` VARCHAR(100),
  `is_active` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_store_org_code` (`org_id`, `code`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`platform_id`) REFERENCES `platforms` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_stores_org_id` ON `stores` (`org_id`);

-- warehouses
CREATE TABLE `warehouses` (
  `warehouse_code` VARCHAR(100) NOT NULL,
  `name` VARCHAR(200) NOT NULL,
  `region` VARCHAR(100),
  `address` VARCHAR(500),
  `capacity_units` INT NOT NULL,
  `is_default` TINYINT(1) NOT NULL,
  `is_active` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_warehouse_org_code` (`org_id`, `warehouse_code`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_warehouses_org_id` ON `warehouses` (`org_id`);

-- suppliers
CREATE TABLE `suppliers` (
  `supplier_code` VARCHAR(100) NOT NULL,
  `name` VARCHAR(300) NOT NULL,
  `contact_name` VARCHAR(100),
  `contact_phone` VARCHAR(100),
  `contact_email` VARCHAR(200),
  `lead_time_days` INT NOT NULL,
  `moq` INT NOT NULL,
  `case_pack_qty` INT NOT NULL,
  `monthly_capacity` INT NOT NULL,
  `shelf_life_days` INT,
  `logistics_cost_per_unit` DECIMAL(18,4) NOT NULL,
  `currency` VARCHAR(10) NOT NULL,
  `payment_terms` VARCHAR(200),
  `status` VARCHAR(30) NOT NULL,
  `rating` DOUBLE,
  `data_source` VARCHAR(30) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_supplier_org_code` (`org_id`, `supplier_code`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_suppliers_org_status` ON `suppliers` (`org_id`, `status`);

-- products
CREATE TABLE `products` (
  `name` VARCHAR(500) NOT NULL,
  `brand` VARCHAR(200),
  `category` VARCHAR(200),
  `description` TEXT,
  `data_source` VARCHAR(50) NOT NULL,
  `is_active` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_products_org_id` ON `products` (`org_id`);

-- product_skus
CREATE TABLE `product_skus` (
  `product_id` INT NOT NULL,
  `sku_code` VARCHAR(200) NOT NULL,
  `title` VARCHAR(500),
  `cost_price` DECIMAL(18,4),
  `sale_price` DECIMAL(18,4),
  `currency` VARCHAR(10) NOT NULL,
  `is_active` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_sku_org_code` (`org_id`, `sku_code`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`product_id`) REFERENCES `products` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_product_skus_org_id` ON `product_skus` (`org_id`);
CREATE INDEX `ix_product_skus_product_id` ON `product_skus` (`product_id`);

-- supplier_skus
CREATE TABLE `supplier_skus` (
  `supplier_id` INT NOT NULL,
  `sku_id` INT NOT NULL,
  `unit_cost` DECIMAL(18,4) NOT NULL,
  `currency` VARCHAR(10) NOT NULL,
  `moq` INT NOT NULL,
  `case_pack_qty` INT NOT NULL,
  `lead_time_days` INT NOT NULL,
  `is_primary` TINYINT(1) NOT NULL,
  `is_active` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_supplier_sku` (`org_id`, `supplier_id`, `sku_id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`sku_id`) REFERENCES `product_skus` (`id`),
  FOREIGN KEY (`supplier_id`) REFERENCES `suppliers` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_supplier_skus_org_id` ON `supplier_skus` (`org_id`);
CREATE INDEX `ix_supplier_skus_sku_id` ON `supplier_skus` (`sku_id`);
CREATE INDEX `ix_supplier_skus_supplier_id` ON `supplier_skus` (`supplier_id`);


-- ---------------------------------------------------------------- 订单
-- orders
CREATE TABLE `orders` (
  `order_no` VARCHAR(200) NOT NULL,
  `platform_id` INT,
  `store_id` INT,
  `status` VARCHAR(50) NOT NULL,
  `total_amount` DECIMAL(18,2) NOT NULL,
  `currency` VARCHAR(10) NOT NULL,
  `ordered_at` DATETIME(6),
  `version` INT NOT NULL,
  `data_source` VARCHAR(30) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_order_org_no` (`org_id`, `order_no`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`store_id`) REFERENCES `stores` (`id`),
  FOREIGN KEY (`platform_id`) REFERENCES `platforms` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_orders_order_no` ON `orders` (`order_no`);
CREATE INDEX `ix_orders_ordered_at` ON `orders` (`ordered_at`);
CREATE INDEX `ix_orders_org_id` ON `orders` (`org_id`);

-- order_items
CREATE TABLE `order_items` (
  `order_id` INT NOT NULL,
  `sku_id` INT,
  `product_id` INT,
  `quantity` INT NOT NULL,
  `unit_price` DECIMAL(18,4) NOT NULL,
  `cost_price` DECIMAL(18,4),
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`order_id`) REFERENCES `orders` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`product_id`) REFERENCES `products` (`id`),
  FOREIGN KEY (`sku_id`) REFERENCES `product_skus` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_order_items_order_id` ON `order_items` (`order_id`);
CREATE INDEX `ix_order_items_org_id` ON `order_items` (`org_id`);


-- ---------------------------------------------------------------- 库存
-- inventory_positions
CREATE TABLE `inventory_positions` (
  `sku_id` INT NOT NULL,
  `store_id` INT,
  `warehouse_id` INT,
  `on_hand` INT NOT NULL,
  `in_transit` INT NOT NULL,
  `committed` INT NOT NULL,
  `safety_stock` INT NOT NULL,
  `version` INT NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_inventory_sku_store` (`org_id`, `sku_id`, `store_id`),
  FOREIGN KEY (`sku_id`) REFERENCES `product_skus` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`warehouse_id`) REFERENCES `warehouses` (`id`),
  FOREIGN KEY (`store_id`) REFERENCES `stores` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_inventory_org_warehouse` ON `inventory_positions` (`org_id`, `warehouse_id`);
CREATE INDEX `ix_inventory_positions_sku_id` ON `inventory_positions` (`sku_id`);
CREATE INDEX `ix_inventory_positions_warehouse_id` ON `inventory_positions` (`warehouse_id`);

-- inventory_transactions
CREATE TABLE `inventory_transactions` (
  `sku_id` INT NOT NULL,
  `store_id` INT,
  `tx_type` VARCHAR(50) NOT NULL,
  `quantity` INT NOT NULL,
  `ref_no` VARCHAR(200),
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`sku_id`) REFERENCES `product_skus` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`store_id`) REFERENCES `stores` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_inventory_transactions_created_at` ON `inventory_transactions` (`created_at`);
CREATE INDEX `ix_inventory_transactions_org_id` ON `inventory_transactions` (`org_id`);
CREATE INDEX `ix_inventory_transactions_sku_id` ON `inventory_transactions` (`sku_id`);


-- ---------------------------------------------------------------- 采购与履约
-- purchase_orders
CREATE TABLE `purchase_orders` (
  `po_no` VARCHAR(100) NOT NULL,
  `plan_id` INT,
  `supplier_name` VARCHAR(300),
  `supplier_id` INT,
  `evidence_object_id` INT,
  `sku_id` INT,
  `quantity` INT NOT NULL,
  `unit_cost` DECIMAL(18,4),
  `total_amount` DECIMAL(18,2),
  `currency` VARCHAR(10) NOT NULL,
  `status` VARCHAR(50) NOT NULL,
  `evidence_url` VARCHAR(500),
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`evidence_object_id`) REFERENCES `storage_objects` (`id`),
  FOREIGN KEY (`plan_id`) REFERENCES `replenishment_plans` (`id`),
  FOREIGN KEY (`sku_id`) REFERENCES `product_skus` (`id`),
  FOREIGN KEY (`supplier_id`) REFERENCES `suppliers` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_purchase_orders_org_id` ON `purchase_orders` (`org_id`);
CREATE INDEX `ix_purchase_orders_po_no` ON `purchase_orders` (`po_no`);
CREATE INDEX `ix_purchase_orders_supplier_id` ON `purchase_orders` (`supplier_id`);

-- purchase_order_items
CREATE TABLE `purchase_order_items` (
  `purchase_order_id` INT NOT NULL,
  `sku_id` INT NOT NULL,
  `quantity` INT NOT NULL,
  `unit_cost` DECIMAL(18,4) NOT NULL,
  `amount` DECIMAL(18,2) NOT NULL,
  `currency` VARCHAR(10) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`sku_id`) REFERENCES `product_skus` (`id`),
  FOREIGN KEY (`purchase_order_id`) REFERENCES `purchase_orders` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_purchase_order_items_org_id` ON `purchase_order_items` (`org_id`);
CREATE INDEX `ix_purchase_order_items_purchase_order_id` ON `purchase_order_items` (`purchase_order_id`);
CREATE INDEX `ix_purchase_order_items_sku_id` ON `purchase_order_items` (`sku_id`);

-- inbound_records
CREATE TABLE `inbound_records` (
  `purchase_order_id` INT NOT NULL,
  `sku_id` INT,
  `received_qty` INT NOT NULL,
  `rejected_qty` INT NOT NULL,
  `inspection_object_id` INT,
  `inspection_note` TEXT,
  `received_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`inspection_object_id`) REFERENCES `storage_objects` (`id`),
  FOREIGN KEY (`sku_id`) REFERENCES `product_skus` (`id`),
  FOREIGN KEY (`purchase_order_id`) REFERENCES `purchase_orders` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_inbound_records_org_id` ON `inbound_records` (`org_id`);
CREATE INDEX `ix_inbound_records_purchase_order_id` ON `inbound_records` (`purchase_order_id`);
CREATE INDEX `ix_inbound_records_sku_id` ON `inbound_records` (`sku_id`);

-- inbound_inspections
CREATE TABLE `inbound_inspections` (
  `po_id` INT NOT NULL,
  `inspected_qty` INT NOT NULL,
  `passed_qty` INT NOT NULL,
  `failed_qty` INT NOT NULL,
  `result` VARCHAR(50) NOT NULL,
  `evidence_url` VARCHAR(500),
  `note` TEXT,
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`po_id`) REFERENCES `purchase_orders` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_inbound_inspections_org_id` ON `inbound_inspections` (`org_id`);
CREATE INDEX `ix_inbound_inspections_po_id` ON `inbound_inspections` (`po_id`);

-- shipment_records
CREATE TABLE `shipment_records` (
  `po_id` INT NOT NULL,
  `tracking_no` VARCHAR(200),
  `carrier` VARCHAR(200),
  `shipped_at` DATETIME(6),
  `eta` DATETIME(6),
  `status` VARCHAR(50) NOT NULL,
  `evidence_url` VARCHAR(500),
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`po_id`) REFERENCES `purchase_orders` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_shipment_records_org_id` ON `shipment_records` (`org_id`);
CREATE INDEX `ix_shipment_records_po_id` ON `shipment_records` (`po_id`);


-- ---------------------------------------------------------------- 选品（M4）
-- demand_profiles
CREATE TABLE `demand_profiles` (
  `sku_id` INT NOT NULL,
  `name` VARCHAR(300),
  `min_history_days` INT NOT NULL,
  `is_active` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`sku_id`) REFERENCES `product_skus` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_demand_profiles_org_id` ON `demand_profiles` (`org_id`);
CREATE INDEX `ix_demand_profiles_sku_id` ON `demand_profiles` (`sku_id`);

-- product_research_profiles
CREATE TABLE `product_research_profiles` (
  `name` VARCHAR(500) NOT NULL,
  `category` VARCHAR(200),
  `target_platform` VARCHAR(100),
  `target_market` VARCHAR(100),
  `status` VARCHAR(50) NOT NULL,
  `notes` TEXT,
  `data_source` VARCHAR(50) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_product_research_profiles_org_id` ON `product_research_profiles` (`org_id`);

-- product_research_sources
CREATE TABLE `product_research_sources` (
  `profile_id` INT NOT NULL,
  `source_type` VARCHAR(50) NOT NULL,
  `source_name` VARCHAR(300) NOT NULL,
  `reference` VARCHAR(500),
  `fetched_at` DATETIME(6),
  `confidence` DOUBLE,
  `payload` JSON,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`profile_id`) REFERENCES `product_research_profiles` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_product_research_sources_org_id` ON `product_research_sources` (`org_id`);
CREATE INDEX `ix_product_research_sources_profile_id` ON `product_research_sources` (`profile_id`);

-- product_weekly_facts
CREATE TABLE `product_weekly_facts` (
  `profile_id` INT NOT NULL,
  `week_start` DATETIME(6) NOT NULL,
  `net_sales_qty` INT NOT NULL,
  `net_revenue` DECIMAL(18,2) NOT NULL,
  `gross_profit` DECIMAL(18,2),
  `competition_index` DOUBLE,
  `trend_score` DOUBLE,
  `currency` VARCHAR(10) NOT NULL,
  `data_source` VARCHAR(50) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`profile_id`) REFERENCES `product_research_profiles` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_product_weekly_facts_org_id` ON `product_weekly_facts` (`org_id`);
CREATE INDEX `ix_product_weekly_facts_profile_id` ON `product_weekly_facts` (`profile_id`);

-- product_selection_results
CREATE TABLE `product_selection_results` (
  `profile_id` INT NOT NULL,
  `total_score` DOUBLE NOT NULL,
  `score_breakdown` JSON,
  `competition_score` DOUBLE,
  `profit_score` DOUBLE,
  `trend_score` DOUBLE,
  `estimated_cost` DECIMAL(18,4),
  `estimated_profit` DECIMAL(18,2),
  `currency` VARCHAR(10) NOT NULL,
  `recommendation` VARCHAR(50),
  `has_unknown_cost` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`profile_id`) REFERENCES `product_research_profiles` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_product_selection_results_org_id` ON `product_selection_results` (`org_id`);
CREATE INDEX `ix_product_selection_results_profile_id` ON `product_selection_results` (`profile_id`);

-- product_reviews
CREATE TABLE `product_reviews` (
  `profile_id` INT NOT NULL,
  `reviewer_id` INT,
  `decision` VARCHAR(50) NOT NULL,
  `comment` TEXT,
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`profile_id`) REFERENCES `product_research_profiles` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_product_reviews_org_id` ON `product_reviews` (`org_id`);
CREATE INDEX `ix_product_reviews_profile_id` ON `product_reviews` (`profile_id`);

-- product_test_decisions
CREATE TABLE `product_test_decisions` (
  `profile_id` INT NOT NULL,
  `decision` VARCHAR(50) NOT NULL,
  `reason` TEXT,
  `decided_by` INT,
  `decided_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`profile_id`) REFERENCES `product_research_profiles` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_product_test_decisions_org_id` ON `product_test_decisions` (`org_id`);
CREATE INDEX `ix_product_test_decisions_profile_id` ON `product_test_decisions` (`profile_id`);

-- selection_runs
CREATE TABLE `selection_runs` (
  `name` VARCHAR(300) NOT NULL,
  `market` VARCHAR(50) NOT NULL,
  `category` VARCHAR(200) NOT NULL,
  `criteria` JSON NOT NULL,
  `margin_threshold` DOUBLE NOT NULL,
  `status` VARCHAR(30) NOT NULL,
  `funnel` JSON,
  `total_scanned` INT NOT NULL,
  `collected_at` DATETIME(6),
  `finished_at` DATETIME(6),
  `data_source` VARCHAR(30) NOT NULL,
  `contains_test_data` TINYINT(1) NOT NULL,
  `notes` TEXT,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_selection_runs_org_id` ON `selection_runs` (`org_id`);

-- selection_items
CREATE TABLE `selection_items` (
  `run_id` INT,
  `market` VARCHAR(50) NOT NULL,
  `asin` VARCHAR(30) NOT NULL,
  `parent_asin` VARCHAR(30),
  `variant_role` VARCHAR(20) NOT NULL,
  `variant_confirmed` TINYINT(1) NOT NULL,
  `url` VARCHAR(600),
  `title` VARCHAR(600),
  `main_image_url` VARCHAR(600),
  `brand` VARCHAR(200),
  `category` VARCHAR(300),
  `listing_date` DATE,
  `price` DECIMAL(18,4),
  `currency` VARCHAR(10) NOT NULL,
  `fulfillment` VARCHAR(20),
  `monthly_bought_text` VARCHAR(120),
  `monthly_bought_low` INT,
  `monthly_bought_high` INT,
  `rank` INT,
  `rank_category` VARCHAR(200),
  `source` VARCHAR(50) NOT NULL,
  `collected_at` DATETIME(6),
  `stage` VARCHAR(30) NOT NULL,
  `bucket` VARCHAR(20) NOT NULL,
  `ai_advice` VARCHAR(20),
  `ai_reason` TEXT,
  `exclude_code` VARCHAR(60),
  `exclude_reason` TEXT,
  `uncertainty_reason` TEXT,
  `last_decision` VARCHAR(20),
  `last_decision_at` DATETIME(6),
  `data_source` VARCHAR(30) NOT NULL,
  `contains_test_data` TINYINT(1) NOT NULL,
  `test_fields` JSON,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`run_id`) REFERENCES `selection_runs` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_selection_items_asin` ON `selection_items` (`asin`);
CREATE INDEX `ix_selection_items_org_id` ON `selection_items` (`org_id`);
CREATE INDEX `ix_selection_items_run_id` ON `selection_items` (`run_id`);

-- selection_snapshots
CREATE TABLE `selection_snapshots` (
  `item_id` INT NOT NULL,
  `snapshot_date` DATE NOT NULL,
  `price` DECIMAL(18,4),
  `currency` VARCHAR(10) NOT NULL,
  `monthly_bought_text` VARCHAR(120),
  `monthly_bought_low` INT,
  `monthly_bought_high` INT,
  `rank` INT,
  `fulfillment` VARCHAR(20),
  `source_status` VARCHAR(30) NOT NULL,
  `note` TEXT,
  `collected_at` DATETIME(6),
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`item_id`) REFERENCES `selection_items` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_selection_snapshots_item_id` ON `selection_snapshots` (`item_id`);
CREATE INDEX `ix_selection_snapshots_org_id` ON `selection_snapshots` (`org_id`);

-- selection_offers
CREATE TABLE `selection_offers` (
  `item_id` INT NOT NULL,
  `supplier_name` VARCHAR(300) NOT NULL,
  `url` VARCHAR(600),
  `spec` VARCHAR(300),
  `set_pieces` INT,
  `unit_price` DECIMAL(18,4),
  `currency` VARCHAR(10) NOT NULL,
  `price_condition` VARCHAR(200),
  `spec_matched` TINYINT(1) NOT NULL,
  `is_comparable` TINYINT(1) NOT NULL,
  `is_selected` TINYINT(1) NOT NULL,
  `evidence` JSON,
  `quoted_at` DATETIME(6),
  `operator_id` INT,
  `note` TEXT,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`item_id`) REFERENCES `selection_items` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_selection_offers_item_id` ON `selection_offers` (`item_id`);
CREATE INDEX `ix_selection_offers_org_id` ON `selection_offers` (`org_id`);

-- selection_cost_models
CREATE TABLE `selection_cost_models` (
  `item_id` INT NOT NULL,
  `mode` VARCHAR(10) NOT NULL,
  `selling_price` DECIMAL(18,2) NOT NULL,
  `price_currency` VARCHAR(10) NOT NULL,
  `fx_rate` DECIMAL(18,8),
  `fx_source` VARCHAR(200),
  `fx_at` DATETIME(6),
  `unit_cost` DECIMAL(18,4),
  `first_leg` DECIMAL(18,4),
  `last_leg` DECIMAL(18,4),
  `fulfillment_fee` DECIMAL(18,2),
  `storage_share` DECIMAL(18,4),
  `ad_reserve` DECIMAL(18,4),
  `platform_fee_rate` DOUBLE,
  `total_cost` DECIMAL(18,2),
  `margin` DOUBLE,
  `threshold` DOUBLE NOT NULL,
  `passes_threshold` TINYINT(1),
  `missing_inputs` JSON,
  `rules` JSON,
  `transit_days_max` INT,
  `contains_test_data` TINYINT(1) NOT NULL,
  `test_fields` JSON,
  `computed_at` DATETIME(6) NOT NULL,
  `operator_id` INT,
  `note` TEXT,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`item_id`) REFERENCES `selection_items` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_selection_cost_models_item_id` ON `selection_cost_models` (`item_id`);
CREATE INDEX `ix_selection_cost_models_org_id` ON `selection_cost_models` (`org_id`);

-- selection_risk_checks
CREATE TABLE `selection_risk_checks` (
  `item_id` INT NOT NULL,
  `check_type` VARCHAR(20) NOT NULL,
  `query_terms` JSON,
  `source` VARCHAR(200),
  `searched_at` DATETIME(6),
  `matches` JSON,
  `images` JSON,
  `similarity_note` TEXT,
  `similarity_level` VARCHAR(20),
  `conclusion` VARCHAR(20),
  `evidence_url` VARCHAR(600),
  `operator_id` INT,
  `note` TEXT,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`item_id`) REFERENCES `selection_items` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_selection_risk_checks_item_id` ON `selection_risk_checks` (`item_id`);
CREATE INDEX `ix_selection_risk_checks_org_id` ON `selection_risk_checks` (`org_id`);

-- selection_decisions
CREATE TABLE `selection_decisions` (
  `item_id` INT NOT NULL,
  `decision` VARCHAR(20) NOT NULL,
  `reason` TEXT,
  `operator_id` INT,
  `operator_name` VARCHAR(100),
  `decided_at` DATETIME(6) NOT NULL,
  `context` JSON,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`item_id`) REFERENCES `selection_items` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_selection_decisions_item_id` ON `selection_decisions` (`item_id`);
CREATE INDEX `ix_selection_decisions_org_id` ON `selection_decisions` (`org_id`);

-- selection_questions
CREATE TABLE `selection_questions` (
  `item_id` INT NOT NULL,
  `stage` VARCHAR(30) NOT NULL,
  `code` VARCHAR(60) NOT NULL,
  `question` TEXT NOT NULL,
  `required_info` TEXT,
  `status` VARCHAR(20) NOT NULL,
  `answer` TEXT,
  `resolved_by` INT,
  `resolved_at` DATETIME(6),
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`item_id`) REFERENCES `selection_items` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_selection_questions_item_id` ON `selection_questions` (`item_id`);
CREATE INDEX `ix_selection_questions_org_id` ON `selection_questions` (`org_id`);

-- env_sources
CREATE TABLE `env_sources` (
  `name` VARCHAR(300) NOT NULL,
  `source_type` VARCHAR(40) NOT NULL,
  `publisher` VARCHAR(300),
  `regions` JSON,
  `currency` VARCHAR(10),
  `unit` VARCHAR(50),
  `credibility` DOUBLE,
  `credibility_basis` VARCHAR(600),
  `typical_lag_hours` INT,
  `url` VARCHAR(600),
  `is_official` TINYINT(1) NOT NULL,
  `active` TINYINT(1) NOT NULL,
  `notes` TEXT,
  `data_source` VARCHAR(30) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_env_sources_org_id` ON `env_sources` (`org_id`);

-- env_documents
CREATE TABLE `env_documents` (
  `source_id` INT,
  `title` VARCHAR(600) NOT NULL,
  `doc_type` VARCHAR(40) NOT NULL,
  `filename` VARCHAR(400),
  `storage_object_id` INT,
  `file_url` VARCHAR(600),
  `raw_text` TEXT,
  `text_hash` VARCHAR(64),
  `period_start` DATE,
  `period_end` DATE,
  `valid_until` DATE,
  `collected_at` DATETIME(6) NOT NULL,
  `parse_status` VARCHAR(20) NOT NULL,
  `parse_note` VARCHAR(600),
  `parse_result` JSON,
  `parser_version` VARCHAR(40),
  `event_count` INT NOT NULL,
  `data_source` VARCHAR(30) NOT NULL,
  `contains_test_data` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`storage_object_id`) REFERENCES `storage_objects` (`id`),
  FOREIGN KEY (`source_id`) REFERENCES `env_sources` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_env_documents_org_id` ON `env_documents` (`org_id`);
CREATE INDEX `ix_env_documents_source_id` ON `env_documents` (`source_id`);

-- env_events
CREATE TABLE `env_events` (
  `doc_id` INT,
  `source_id` INT,
  `event_type` VARCHAR(40) NOT NULL,
  `object_name` VARCHAR(400) NOT NULL,
  `change_text` TEXT,
  `direction` VARCHAR(10),
  `change_pct` DOUBLE,
  `change_value` DECIMAL(18,6),
  `currency` VARCHAR(10),
  `unit` VARCHAR(50),
  `apply_countries` JSON,
  `apply_markets` JSON,
  `apply_categories` JSON,
  `apply_channels` JSON,
  `apply_routes` JSON,
  `effective_from` DATE,
  `effective_to` DATE,
  `claim_type` VARCHAR(20) NOT NULL,
  `claim_evidence` VARCHAR(600),
  `credibility` DOUBLE,
  `credibility_basis` VARCHAR(600),
  `cross_verified` TINYINT(1) NOT NULL,
  `cross_check_note` TEXT,
  `impact_level` VARCHAR(20),
  `impact_note` TEXT,
  `affected_item_estimate` INT,
  `status` VARCHAR(20) NOT NULL,
  `structured_payload` JSON,
  `suggested_param_key` VARCHAR(120),
  `suggested_param_value` DECIMAL(18,6),
  `data_source` VARCHAR(30) NOT NULL,
  `contains_test_data` TINYINT(1) NOT NULL,
  `event_state` VARCHAR(30),
  `event_approval_status` VARCHAR(30),
  `source_tier` VARCHAR(4),
  `credibility_breakdown` JSON,
  `verification_gaps` JSON,
  `require_second_source` TINYINT(1) NOT NULL,
  `second_source_ok` TINYINT(1) NOT NULL,
  `policy_json` JSON,
  `applicable_ok` TINYINT(1),
  `applicable_note` TEXT,
  `verified_at` DATETIME(6),
  `approved_by` INT,
  `approved_at` DATETIME(6),
  `state_changed_at` DATETIME(6),
  `version` INT NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`source_id`) REFERENCES `env_sources` (`id`),
  FOREIGN KEY (`doc_id`) REFERENCES `env_documents` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_env_events_doc_id` ON `env_events` (`doc_id`);
CREATE INDEX `ix_env_events_org_id` ON `env_events` (`org_id`);
CREATE INDEX `ix_env_events_source_id` ON `env_events` (`source_id`);

-- cost_parameters
CREATE TABLE `cost_parameters` (
  `param_key` VARCHAR(120) NOT NULL,
  `scope_sig` VARCHAR(200) NOT NULL,
  `country` VARCHAR(20),
  `market` VARCHAR(20),
  `category` VARCHAR(120),
  `channel` VARCHAR(20),
  `route` VARCHAR(120),
  `asin` VARCHAR(30),
  `value` DECIMAL(18,6),
  `value_text` VARCHAR(200),
  `currency` VARCHAR(10),
  `unit` VARCHAR(50),
  `value_type` VARCHAR(20) NOT NULL,
  `source_id` INT,
  `event_id` INT,
  `evidence` TEXT,
  `credibility` DOUBLE,
  `effective_from` DATE,
  `effective_to` DATE,
  `version` INT NOT NULL,
  `approval_status` VARCHAR(20) NOT NULL,
  `approved_by` INT,
  `approved_at` DATETIME(6),
  `is_current` TINYINT(1) NOT NULL,
  `superseded_by` INT,
  `data_source` VARCHAR(30) NOT NULL,
  `contains_test_data` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`source_id`) REFERENCES `env_sources` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`event_id`) REFERENCES `env_events` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_cost_parameters_asin` ON `cost_parameters` (`asin`);
CREATE INDEX `ix_cost_parameters_org_id` ON `cost_parameters` (`org_id`);
CREATE INDEX `ix_cost_parameters_param_key` ON `cost_parameters` (`param_key`);
CREATE INDEX `ix_cost_parameters_scope_sig` ON `cost_parameters` (`scope_sig`);

-- cost_parameter_versions
CREATE TABLE `cost_parameter_versions` (
  `param_id` INT NOT NULL,
  `param_key` VARCHAR(120) NOT NULL,
  `scope_sig` VARCHAR(200) NOT NULL,
  `version` INT NOT NULL,
  `old_value` DECIMAL(18,6),
  `new_value` DECIMAL(18,6),
  `old_value_type` VARCHAR(20),
  `new_value_type` VARCHAR(20),
  `change_pct` DOUBLE,
  `reason` TEXT,
  `evidence` TEXT,
  `source_event_id` INT,
  `request_id` INT,
  `operator_id` INT,
  `operator_name` VARCHAR(120),
  `approver_id` INT,
  `approver_name` VARCHAR(120),
  `approved_at` DATETIME(6),
  `data_source` VARCHAR(30) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`source_event_id`) REFERENCES `env_events` (`id`),
  FOREIGN KEY (`param_id`) REFERENCES `cost_parameters` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_cost_parameter_versions_org_id` ON `cost_parameter_versions` (`org_id`);
CREATE INDEX `ix_cost_parameter_versions_param_id` ON `cost_parameter_versions` (`param_id`);
CREATE INDEX `ix_cost_parameter_versions_param_key` ON `cost_parameter_versions` (`param_key`);

-- param_change_requests
CREATE TABLE `param_change_requests` (
  `event_id` INT,
  `param_key` VARCHAR(120) NOT NULL,
  `scope_sig` VARCHAR(200) NOT NULL,
  `scope` JSON,
  `old_value` DECIMAL(18,6),
  `old_param_id` INT,
  `proposed_value` DECIMAL(18,6),
  `proposed_value_type` VARCHAR(20) NOT NULL,
  `currency` VARCHAR(10),
  `unit` VARCHAR(50),
  `effective_from` DATE,
  `requested_by_type` VARCHAR(10) NOT NULL,
  `requested_by` INT,
  `requested_at` DATETIME(6) NOT NULL,
  `reason` TEXT,
  `evidence` TEXT,
  `credibility` DOUBLE,
  `impact` JSON,
  `status` VARCHAR(20) NOT NULL,
  `blocked_reason` VARCHAR(600),
  `decided_by` INT,
  `decided_by_name` VARCHAR(120),
  `decided_at` DATETIME(6),
  `decision_note` TEXT,
  `result_param_id` INT,
  `data_source` VARCHAR(30) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`event_id`) REFERENCES `env_events` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`result_param_id`) REFERENCES `cost_parameters` (`id`),
  FOREIGN KEY (`old_param_id`) REFERENCES `cost_parameters` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_param_change_requests_event_id` ON `param_change_requests` (`event_id`);
CREATE INDEX `ix_param_change_requests_org_id` ON `param_change_requests` (`org_id`);
CREATE INDEX `ix_param_change_requests_param_key` ON `param_change_requests` (`param_key`);

-- recalc_tasks
CREATE TABLE `recalc_tasks` (
  `trigger_type` VARCHAR(40) NOT NULL,
  `trigger_event_id` INT,
  `trigger_request_id` INT,
  `reason` TEXT,
  `scope` JSON,
  `param_versions` JSON,
  `affected_item_count` INT NOT NULL,
  `status` VARCHAR(20) NOT NULL,
  `items` JSON,
  `below_threshold_count` INT NOT NULL,
  `started_at` DATETIME(6) NOT NULL,
  `finished_at` DATETIME(6),
  `contains_test_data` TINYINT(1) NOT NULL,
  `data_source` VARCHAR(30) NOT NULL,
  `event_type` VARCHAR(60),
  `event_key` VARCHAR(200),
  `mode` VARCHAR(20) NOT NULL,
  `async_task_id` INT,
  `affected_product_ids` JSON,
  `idempotency_hit` TINYINT(1) NOT NULL,
  `paused_at` DATETIME(6),
  `attempts` INT NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`trigger_event_id`) REFERENCES `env_events` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`async_task_id`) REFERENCES `async_tasks` (`id`),
  FOREIGN KEY (`trigger_request_id`) REFERENCES `param_change_requests` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_recalc_tasks_org_id` ON `recalc_tasks` (`org_id`);
CREATE UNIQUE INDEX `uq_recalc_event_key` ON `recalc_tasks` (`event_key`);

-- scenario_runs
CREATE TABLE `scenario_runs` (
  `item_id` INT,
  `asin` VARCHAR(30),
  `title` VARCHAR(600),
  `method` VARCHAR(20) NOT NULL,
  `base_param_versions` JSON,
  `assumptions` JSON,
  `results` JSON,
  `conclusion` VARCHAR(600),
  `uncertainty` TEXT,
  `inputs_source` TEXT,
  `iterations` INT,
  `seed` INT,
  `value_type` VARCHAR(20) NOT NULL,
  `contains_test_data` TINYINT(1) NOT NULL,
  `data_source` VARCHAR(30) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`item_id`) REFERENCES `selection_items` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_scenario_runs_item_id` ON `scenario_runs` (`item_id`);
CREATE INDEX `ix_scenario_runs_org_id` ON `scenario_runs` (`org_id`);

-- strategy_profiles
CREATE TABLE `strategy_profiles` (
  `name` VARCHAR(300) NOT NULL,
  `business_line` VARCHAR(20) NOT NULL,
  `country` VARCHAR(20),
  `market` VARCHAR(20),
  `category` VARCHAR(120),
  `channel` VARCHAR(20),
  `version` INT NOT NULL,
  `margin_threshold` DOUBLE NOT NULL,
  `weights` JSON NOT NULL,
  `hard_gates` JSON NOT NULL,
  `rules` JSON,
  `status` VARCHAR(20) NOT NULL,
  `approved_by` INT,
  `approved_by_name` VARCHAR(120),
  `approved_at` DATETIME(6),
  `change_note` TEXT,
  `data_source` VARCHAR(30) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_strategy_profiles_org_id` ON `strategy_profiles` (`org_id`);

-- env_event_sources
CREATE TABLE `env_event_sources` (
  `event_id` INT NOT NULL,
  `source_id` INT,
  `doc_id` INT,
  `role` VARCHAR(20) NOT NULL,
  `source_tier` VARCHAR(4),
  `independent` TINYINT(1) NOT NULL,
  `quote` TEXT,
  `url` VARCHAR(600),
  `published_at` DATETIME(6),
  `fetched_at` DATETIME(6) NOT NULL,
  `note` TEXT,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_event_source` (`event_id`, `source_id`, `url`),
  FOREIGN KEY (`event_id`) REFERENCES `env_events` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`doc_id`) REFERENCES `env_documents` (`id`),
  FOREIGN KEY (`source_id`) REFERENCES `env_sources` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_env_event_sources_event_id` ON `env_event_sources` (`event_id`);
CREATE INDEX `ix_env_event_sources_org_id` ON `env_event_sources` (`org_id`);
CREATE INDEX `ix_env_event_sources_source_id` ON `env_event_sources` (`source_id`);

-- env_event_versions
CREATE TABLE `env_event_versions` (
  `event_id` INT NOT NULL,
  `version` INT NOT NULL,
  `snapshot` JSON,
  `changed_fields` JSON,
  `change_reason` TEXT,
  `contains_test_data` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_event_version` (`event_id`, `version`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`event_id`) REFERENCES `env_events` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_env_event_versions_event_id` ON `env_event_versions` (`event_id`);
CREATE INDEX `ix_env_event_versions_org_id` ON `env_event_versions` (`org_id`);

-- env_event_approvals
CREATE TABLE `env_event_approvals` (
  `event_id` INT NOT NULL,
  `action` VARCHAR(20) NOT NULL,
  `from_state` VARCHAR(30),
  `to_state` VARCHAR(30),
  `from_approval_status` VARCHAR(30),
  `to_approval_status` VARCHAR(30),
  `actor_id` INT,
  `actor_role` VARCHAR(60),
  `reason` TEXT,
  `decided_at` DATETIME(6) NOT NULL,
  `submitted_by` INT,
  `is_self_approval` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`event_id`) REFERENCES `env_events` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_env_event_approvals_event_id` ON `env_event_approvals` (`event_id`);
CREATE INDEX `ix_env_event_approvals_org_id` ON `env_event_approvals` (`org_id`);

-- duty_rules
CREATE TABLE `duty_rules` (
  `hs_code` VARCHAR(20),
  `origin_country` VARCHAR(20),
  `dest_country` VARCHAR(20) NOT NULL,
  `dest_region` VARCHAR(40),
  `duty_type` VARCHAR(30) NOT NULL,
  `rate` DECIMAL(18,8),
  `amount_per_unit` DECIMAL(18,6),
  `currency` VARCHAR(10),
  `basis` VARCHAR(40) NOT NULL,
  `exemption_amount` DECIMAL(18,6),
  `exemption_currency` VARCHAR(10),
  `is_exempt` TINYINT(1) NOT NULL,
  `calc_order` INT NOT NULL,
  `conditions` JSON,
  `policy_title` VARCHAR(400),
  `policy_url` VARCHAR(600),
  `source_id` INT,
  `event_id` INT,
  `effective_from` DATE,
  `effective_to` DATE,
  `version` INT NOT NULL,
  `status` VARCHAR(20) NOT NULL,
  `superseded_by` INT,
  `approved_by` INT,
  `approved_at` DATETIME(6),
  `contains_test_data` TINYINT(1) NOT NULL,
  `data_source` VARCHAR(30) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`event_id`) REFERENCES `env_events` (`id`),
  FOREIGN KEY (`source_id`) REFERENCES `env_sources` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_duty_rules_dest_country` ON `duty_rules` (`dest_country`);
CREATE INDEX `ix_duty_rules_hs_code` ON `duty_rules` (`hs_code`);
CREATE INDEX `ix_duty_rules_org_id` ON `duty_rules` (`org_id`);

-- product_customs_profiles
CREATE TABLE `product_customs_profiles` (
  `item_id` INT,
  `asin` VARCHAR(30),
  `hs_code` VARCHAR(20),
  `hs_confirmed` TINYINT(1) NOT NULL,
  `hs_source` VARCHAR(200),
  `origin_country` VARCHAR(20),
  `dest_country` VARCHAR(20) NOT NULL,
  `declared_value` DECIMAL(18,6),
  `currency` VARCHAR(10) NOT NULL,
  `incoterm` VARCHAR(20),
  `weight_kg` DECIMAL(18,6),
  `note` TEXT,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_customs_item_dest` (`item_id`, `dest_country`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`item_id`) REFERENCES `selection_items` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_product_customs_profiles_asin` ON `product_customs_profiles` (`asin`);
CREATE INDEX `ix_product_customs_profiles_dest_country` ON `product_customs_profiles` (`dest_country`);
CREATE INDEX `ix_product_customs_profiles_item_id` ON `product_customs_profiles` (`item_id`);
CREATE INDEX `ix_product_customs_profiles_org_id` ON `product_customs_profiles` (`org_id`);

-- duty_calculations
CREATE TABLE `duty_calculations` (
  `item_id` INT,
  `asin` VARCHAR(30),
  `hs_code` VARCHAR(20),
  `origin_country` VARCHAR(20),
  `dest_country` VARCHAR(30) NOT NULL,
  `declared_value` DECIMAL(18,6),
  `declared_currency` VARCHAR(10),
  `duty_amount` DECIMAL(18,6),
  `other_tax_amount` DECIMAL(18,6),
  `total_tax` DECIMAL(18,6),
  `landed_cost` DECIMAL(18,6),
  `landed_currency` VARCHAR(10),
  `rule_ids` JSON,
  `rule_versions` JSON,
  `breakdown` JSON,
  `rule_version` VARCHAR(60),
  `model_version` VARCHAR(60),
  `status` VARCHAR(30) NOT NULL,
  `status_note` TEXT,
  `mode` VARCHAR(20) NOT NULL,
  `computed_at` DATETIME(6) NOT NULL,
  `computed_by` INT,
  `contains_test_data` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`item_id`) REFERENCES `selection_items` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_duty_calculations_asin` ON `duty_calculations` (`asin`);
CREATE INDEX `ix_duty_calculations_item_id` ON `duty_calculations` (`item_id`);
CREATE INDEX `ix_duty_calculations_org_id` ON `duty_calculations` (`org_id`);

-- credibility_rules
CREATE TABLE `credibility_rules` (
  `scope` VARCHAR(20) NOT NULL,
  `scope_key` VARCHAR(60),
  `gate` DECIMAL(18,8) NOT NULL,
  `notice_level` DECIMAL(18,8),
  `second_source_required` TINYINT(1) NOT NULL,
  `approval_required` TINYINT(1) NOT NULL,
  `effective_from` DATETIME(6) NOT NULL,
  `version` INT NOT NULL,
  `reason` TEXT,
  `status` VARCHAR(20) NOT NULL,
  `superseded_by` INT,
  `changed_by` INT,
  `contains_test_data` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_cred_scope` ON `credibility_rules` (`scope`, `scope_key`, `status`);
CREATE INDEX `ix_credibility_rules_org_id` ON `credibility_rules` (`org_id`);

-- supplier_quote_history
CREATE TABLE `supplier_quote_history` (
  `item_id` INT,
  `asin` VARCHAR(30),
  `supplier_id` INT,
  `supplier_name` VARCHAR(300),
  `offer_id` INT,
  `product_identity` VARCHAR(300),
  `spec` VARCHAR(300),
  `material` VARCHAR(200),
  `dimensions` VARCHAR(200),
  `weight_kg` DECIMAL(18,6),
  `set_pieces` INT,
  `purchase_qty` INT,
  `moq` INT,
  `price_unit` VARCHAR(50),
  `currency` VARCHAR(10) NOT NULL,
  `quoted_at` DATETIME(6),
  `tax_included` TINYINT(1),
  `freight_included` TINYINT(1),
  `quote_amount` DECIMAL(18,6),
  `fx_to_cny` DECIMAL(18,8),
  `normalized_unit_price` DECIMAL(18,6),
  `normalization` JSON,
  `comparable` TINYINT(1) NOT NULL,
  `incomparable_reason` VARCHAR(200),
  `raw_payload` JSON,
  `source_id` INT,
  `captured_by` INT,
  `contains_test_data` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`offer_id`) REFERENCES `selection_offers` (`id`),
  FOREIGN KEY (`item_id`) REFERENCES `selection_items` (`id`),
  FOREIGN KEY (`source_id`) REFERENCES `env_sources` (`id`),
  FOREIGN KEY (`supplier_id`) REFERENCES `suppliers` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_supplier_quote_history_asin` ON `supplier_quote_history` (`asin`);
CREATE INDEX `ix_supplier_quote_history_item_id` ON `supplier_quote_history` (`item_id`);
CREATE INDEX `ix_supplier_quote_history_org_id` ON `supplier_quote_history` (`org_id`);
CREATE INDEX `ix_supplier_quote_history_supplier_id` ON `supplier_quote_history` (`supplier_id`);

-- supplier_quote_reviews
CREATE TABLE `supplier_quote_reviews` (
  `quote_id` INT NOT NULL,
  `item_id` INT,
  `baseline_quote_id` INT,
  `baseline_price` DECIMAL(18,6),
  `new_price` DECIMAL(18,6),
  `deviation_rate` DECIMAL(18,8),
  `level` VARCHAR(20) NOT NULL,
  `threshold_used` JSON,
  `reason_code` VARCHAR(40),
  `reason_note` TEXT,
  `review_status` VARCHAR(20) NOT NULL,
  `reviewer_id` INT,
  `reviewed_at` DATETIME(6),
  `review_note` TEXT,
  `applied_param_id` INT,
  `applied_at` DATETIME(6),
  `recalc_task_id` INT,
  `needs_manual_check` TINYINT(1) NOT NULL,
  `contains_test_data` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`applied_param_id`) REFERENCES `cost_parameters` (`id`),
  FOREIGN KEY (`item_id`) REFERENCES `selection_items` (`id`),
  FOREIGN KEY (`recalc_task_id`) REFERENCES `recalc_tasks` (`id`),
  FOREIGN KEY (`baseline_quote_id`) REFERENCES `supplier_quote_history` (`id`),
  FOREIGN KEY (`quote_id`) REFERENCES `supplier_quote_history` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_supplier_quote_reviews_item_id` ON `supplier_quote_reviews` (`item_id`);
CREATE INDEX `ix_supplier_quote_reviews_org_id` ON `supplier_quote_reviews` (`org_id`);
CREATE INDEX `ix_supplier_quote_reviews_quote_id` ON `supplier_quote_reviews` (`quote_id`);

-- scenario_profiles
CREATE TABLE `scenario_profiles` (
  `name` VARCHAR(20) NOT NULL,
  `label` VARCHAR(60),
  `business_line` VARCHAR(20) NOT NULL,
  `params` JSON,
  `is_default` TINYINT(1) NOT NULL,
  `version` INT NOT NULL,
  `effective_from` DATETIME(6) NOT NULL,
  `status` VARCHAR(20) NOT NULL,
  `reason` TEXT,
  `changed_by` INT,
  `contains_test_data` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_scenario_ver` (`org_id`, `business_line`, `name`, `version`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_scenario_profiles_org_id` ON `scenario_profiles` (`org_id`);

-- rd_projects
CREATE TABLE `rd_projects` (
  `project_code` VARCHAR(60) NOT NULL,
  `name` VARCHAR(300) NOT NULL,
  `business_line` VARCHAR(20) NOT NULL,
  `product_ref` VARCHAR(120),
  `linked_item_id` INT,
  `linked_product_id` INT,
  `status` VARCHAR(20) NOT NULL,
  `owner_id` INT,
  `target_launch_at` DATE,
  `expected_monthly_sales` INT,
  `planned_first_batch_qty` INT,
  `currency` VARCHAR(10) NOT NULL,
  `terminated_at` DATETIME(6),
  `terminate_reason` TEXT,
  `note` TEXT,
  `contains_test_data` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_rd_project_code` (`org_id`, `project_code`),
  FOREIGN KEY (`linked_item_id`) REFERENCES `selection_items` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`linked_product_id`) REFERENCES `products` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_rd_projects_org_id` ON `rd_projects` (`org_id`);
CREATE INDEX `ix_rd_projects_project_code` ON `rd_projects` (`project_code`);

-- product_rd_cost_items
CREATE TABLE `product_rd_cost_items` (
  `project_id` INT NOT NULL,
  `cost_type` VARCHAR(30) NOT NULL,
  `name` VARCHAR(200) NOT NULL,
  `amount` DECIMAL(18,6),
  `currency` VARCHAR(10) NOT NULL,
  `incurred_at` DATE,
  `payment_status` VARCHAR(20) NOT NULL,
  `one_time` TINYINT(1) NOT NULL,
  `amortizable` TINYINT(1) NOT NULL,
  `amortization_mode` VARCHAR(20),
  `amortization_months` INT,
  `first_batch_qty` INT,
  `supplier_name` VARCHAR(300),
  `invoice_url` VARCHAR(600),
  `source_id` INT,
  `status` VARCHAR(20) NOT NULL,
  `note` TEXT,
  `contains_test_data` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`source_id`) REFERENCES `env_sources` (`id`),
  FOREIGN KEY (`project_id`) REFERENCES `rd_projects` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_product_rd_cost_items_org_id` ON `product_rd_cost_items` (`org_id`);
CREATE INDEX `ix_product_rd_cost_items_project_id` ON `product_rd_cost_items` (`project_id`);

-- product_amortization_records
CREATE TABLE `product_amortization_records` (
  `project_id` INT,
  `cost_item_id` INT NOT NULL,
  `item_id` INT,
  `mode` VARCHAR(20) NOT NULL,
  `period_key` VARCHAR(30) NOT NULL,
  `base_qty` DECIMAL(18,2),
  `monthly_sales_used` DECIMAL(18,2),
  `months_used` INT,
  `amortized_amount` DECIMAL(18,6),
  `cumulative_amount` DECIMAL(18,6),
  `remaining_amount` DECIMAL(18,6),
  `currency` VARCHAR(10) NOT NULL,
  `unit_amortized_cost` DECIMAL(18,6),
  `revision` INT NOT NULL,
  `status` VARCHAR(20) NOT NULL,
  `note` TEXT,
  `computed_at` DATETIME(6) NOT NULL,
  `model_version` VARCHAR(60),
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_amort_item_period` (`cost_item_id`, `period_key`, `mode`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`item_id`) REFERENCES `selection_items` (`id`),
  FOREIGN KEY (`cost_item_id`) REFERENCES `product_rd_cost_items` (`id`),
  FOREIGN KEY (`project_id`) REFERENCES `rd_projects` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_product_amortization_records_cost_item_id` ON `product_amortization_records` (`cost_item_id`);
CREATE INDEX `ix_product_amortization_records_item_id` ON `product_amortization_records` (`item_id`);
CREATE INDEX `ix_product_amortization_records_org_id` ON `product_amortization_records` (`org_id`);
CREATE INDEX `ix_product_amortization_records_project_id` ON `product_amortization_records` (`project_id`);

-- exchange_rate_history
CREATE TABLE `exchange_rate_history` (
  `base_ccy` VARCHAR(10) NOT NULL,
  `quote_ccy` VARCHAR(10) NOT NULL,
  `rate` DECIMAL(18,8) NOT NULL,
  `rate_type` VARCHAR(30) NOT NULL,
  `source` VARCHAR(30) NOT NULL,
  `source_detail` VARCHAR(300),
  `collected_at` DATETIME(6) NOT NULL,
  `effective_at` DATETIME(6),
  `status` VARCHAR(20) NOT NULL,
  `status_note` TEXT,
  `prev_rate` DECIMAL(18,8),
  `change_rate` DECIMAL(18,8),
  `raw_payload` JSON,
  `fetch_task_id` INT,
  `contains_test_data` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_fx_point` (`base_ccy`, `quote_ccy`, `collected_at`, `source`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_exchange_rate_history_base_ccy` ON `exchange_rate_history` (`base_ccy`);
CREATE INDEX `ix_exchange_rate_history_org_id` ON `exchange_rate_history` (`org_id`);
CREATE INDEX `ix_exchange_rate_history_quote_ccy` ON `exchange_rate_history` (`quote_ccy`);

-- product_cost_snapshots
CREATE TABLE `product_cost_snapshots` (
  `item_id` INT,
  `asin` VARCHAR(30),
  `mode` VARCHAR(20) NOT NULL,
  `currency` VARCHAR(10) NOT NULL,
  `purchase_cost` DECIMAL(18,6),
  `first_leg_cost` DECIMAL(18,6),
  `last_leg_cost` DECIMAL(18,6),
  `fulfillment_cost` DECIMAL(18,6),
  `storage_cost` DECIMAL(18,6),
  `customs_duty` DECIMAL(18,6),
  `clearance_fee` DECIMAL(18,6),
  `other_cost` DECIMAL(18,6),
  `amortized_rd_cost` DECIMAL(18,6),
  `total_cost` DECIMAL(18,6),
  `breakdown` JSON,
  `param_versions` JSON,
  `duty_calc_id` INT,
  `trigger_type` VARCHAR(40),
  `trigger_id` INT,
  `recalc_task_id` INT,
  `model_version` VARCHAR(60),
  `is_current` TINYINT(1) NOT NULL,
  `snapshot_at` DATETIME(6) NOT NULL,
  `contains_test_data` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`recalc_task_id`) REFERENCES `recalc_tasks` (`id`),
  FOREIGN KEY (`duty_calc_id`) REFERENCES `duty_calculations` (`id`),
  FOREIGN KEY (`item_id`) REFERENCES `selection_items` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_cost_snap_item_mode` ON `product_cost_snapshots` (`item_id`, `mode`, `is_current`);
CREATE INDEX `ix_product_cost_snapshots_asin` ON `product_cost_snapshots` (`asin`);
CREATE INDEX `ix_product_cost_snapshots_org_id` ON `product_cost_snapshots` (`org_id`);

-- product_profit_snapshots
CREATE TABLE `product_profit_snapshots` (
  `item_id` INT,
  `asin` VARCHAR(30),
  `mode` VARCHAR(20) NOT NULL,
  `scenario` VARCHAR(20) NOT NULL,
  `currency` VARCHAR(10) NOT NULL,
  `price` DECIMAL(18,6),
  `unit_cost` DECIMAL(18,6),
  `total_cost` DECIMAL(18,6),
  `gross_profit` DECIMAL(18,6),
  `net_profit` DECIMAL(18,6),
  `net_margin` DECIMAL(18,8),
  `contribution_margin` DECIMAL(18,8),
  `break_even_price` DECIMAL(18,6),
  `break_even_qty` DECIMAL(18,2),
  `risk_level` VARCHAR(20),
  `recommendation` VARCHAR(200),
  `cost_snapshot_id` INT,
  `trigger_type` VARCHAR(40),
  `trigger_id` INT,
  `recalc_task_id` INT,
  `model_version` VARCHAR(60),
  `is_current` TINYINT(1) NOT NULL,
  `snapshot_at` DATETIME(6) NOT NULL,
  `contains_test_data` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`cost_snapshot_id`) REFERENCES `product_cost_snapshots` (`id`),
  FOREIGN KEY (`item_id`) REFERENCES `selection_items` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`recalc_task_id`) REFERENCES `recalc_tasks` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_product_profit_snapshots_asin` ON `product_profit_snapshots` (`asin`);
CREATE INDEX `ix_product_profit_snapshots_org_id` ON `product_profit_snapshots` (`org_id`);
CREATE INDEX `ix_profit_snap_item` ON `product_profit_snapshots` (`item_id`, `mode`, `scenario`, `is_current`);


-- ---------------------------------------------------------------- 补货单据（M6）
-- replenishment_cost_cards
CREATE TABLE `replenishment_cost_cards` (
  `sku_id` INT NOT NULL,
  `supplier_name` VARCHAR(300),
  `supplier_id` INT,
  `evidence_object_id` INT,
  `unit_cost` DECIMAL(18,4),
  `currency` VARCHAR(10) NOT NULL,
  `lead_time_days` INT NOT NULL,
  `moq` INT NOT NULL,
  `logistics_cost_per_unit` DECIMAL(18,4) NOT NULL,
  `is_active` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`sku_id`) REFERENCES `product_skus` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`evidence_object_id`) REFERENCES `storage_objects` (`id`),
  FOREIGN KEY (`supplier_id`) REFERENCES `suppliers` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_replenishment_cost_cards_org_id` ON `replenishment_cost_cards` (`org_id`);
CREATE INDEX `ix_replenishment_cost_cards_sku_id` ON `replenishment_cost_cards` (`sku_id`);
CREATE INDEX `ix_replenishment_cost_cards_supplier_id` ON `replenishment_cost_cards` (`supplier_id`);

-- replenishment_rules
CREATE TABLE `replenishment_rules` (
  `name` VARCHAR(200) NOT NULL,
  `is_default` TINYINT(1) NOT NULL,
  `service_level` DOUBLE NOT NULL,
  `review_period_days` INT NOT NULL,
  `budget_limit` DECIMAL(18,2),
  `allow_budget_override` TINYINT(1) NOT NULL,
  `constraints` JSON,
  `version` VARCHAR(32) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_replenishment_rules_org_id` ON `replenishment_rules` (`org_id`);

-- replenishment_plans
CREATE TABLE `replenishment_plans` (
  `plan_no` VARCHAR(100) NOT NULL,
  `plan_type` VARCHAR(50) NOT NULL,
  `status` VARCHAR(50) NOT NULL,
  `sku_id` INT NOT NULL,
  `store_id` INT,
  `forecast_run_id` INT,
  `suggested_qty` INT NOT NULL,
  `suggested_amount` DECIMAL(18,2) NOT NULL,
  `currency` VARCHAR(10) NOT NULL,
  `calculation_snapshot` JSON,
  `warnings` JSON,
  `idempotency_key` VARCHAR(200),
  `submitted_by` INT,
  `approved_by` INT,
  `approved_at` DATETIME(6),
  `rejection_reason` TEXT,
  `ai_note` TEXT,
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`store_id`) REFERENCES `stores` (`id`),
  FOREIGN KEY (`sku_id`) REFERENCES `product_skus` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_replenishment_plans_created_at` ON `replenishment_plans` (`created_at`);
CREATE INDEX `ix_replenishment_plans_idempotency_key` ON `replenishment_plans` (`idempotency_key`);
CREATE INDEX `ix_replenishment_plans_org_id` ON `replenishment_plans` (`org_id`);
CREATE INDEX `ix_replenishment_plans_plan_no` ON `replenishment_plans` (`plan_no`);
CREATE INDEX `ix_replenishment_plans_sku_id` ON `replenishment_plans` (`sku_id`);

-- replenishment_items
CREATE TABLE `replenishment_items` (
  `task_id` INT NOT NULL,
  `sku_id` INT NOT NULL,
  `supplier_id` INT,
  `warehouse_id` INT,
  `on_hand` INT NOT NULL,
  `in_transit` INT NOT NULL,
  `committed` INT NOT NULL,
  `inventory_position` DOUBLE NOT NULL,
  `forecast_demand` DOUBLE NOT NULL,
  `safety_stock` DOUBLE NOT NULL,
  `reorder_point` DOUBLE NOT NULL,
  `target_stock` DOUBLE NOT NULL,
  `raw_quantity` INT NOT NULL,
  `suggested_qty` INT NOT NULL,
  `unit_cost` DECIMAL(18,4) NOT NULL,
  `suggested_amount` DECIMAL(18,2) NOT NULL,
  `currency` VARCHAR(10) NOT NULL,
  `expected_stockout_date` DATE,
  `expected_arrival_date` DATE,
  `risk_level` VARCHAR(20) NOT NULL,
  `suggestion_type` VARCHAR(20) NOT NULL,
  `reason` TEXT,
  `warnings` JSON,
  `calculation` JSON,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`warehouse_id`) REFERENCES `warehouses` (`id`),
  FOREIGN KEY (`sku_id`) REFERENCES `product_skus` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`supplier_id`) REFERENCES `suppliers` (`id`),
  FOREIGN KEY (`task_id`) REFERENCES `replenishment_tasks` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_replenishment_items_org_id` ON `replenishment_items` (`org_id`);
CREATE INDEX `ix_replenishment_items_sku_id` ON `replenishment_items` (`sku_id`);
CREATE INDEX `ix_replenishment_items_task_id` ON `replenishment_items` (`task_id`);

-- replenishment_tasks
CREATE TABLE `replenishment_tasks` (
  `task_no` VARCHAR(100) NOT NULL,
  `plan_type` VARCHAR(20) NOT NULL,
  `status` VARCHAR(30) NOT NULL,
  `rule_id` INT,
  `forecast_task_id` INT,
  `store_id` INT,
  `warehouse_id` INT,
  `demand_source` VARCHAR(30),
  `idempotency_key` VARCHAR(200),
  `submitted_by` INT,
  `approved_by` INT,
  `approved_at` DATETIME(6),
  `rejection_reason` TEXT,
  `total_qty` INT NOT NULL,
  `total_amount` DECIMAL(18,2) NOT NULL,
  `currency` VARCHAR(10) NOT NULL,
  `budget_limit` DECIMAL(18,2),
  `budget_committed` DECIMAL(18,2),
  `risk_summary` JSON,
  `warnings` JSON,
  `dependency_snapshot` JSON,
  `rules_version` VARCHAR(32),
  `ai_note` TEXT,
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`store_id`) REFERENCES `stores` (`id`),
  FOREIGN KEY (`rule_id`) REFERENCES `replenishment_rules` (`id`),
  FOREIGN KEY (`warehouse_id`) REFERENCES `warehouses` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_replenishment_tasks_created_at` ON `replenishment_tasks` (`created_at`);
CREATE INDEX `ix_replenishment_tasks_idempotency_key` ON `replenishment_tasks` (`idempotency_key`);
CREATE INDEX `ix_replenishment_tasks_org_id` ON `replenishment_tasks` (`org_id`);
CREATE INDEX `ix_replenishment_tasks_task_no` ON `replenishment_tasks` (`task_no`);

-- replenishment_approvals
CREATE TABLE `replenishment_approvals` (
  `task_id` INT NOT NULL,
  `approver_id` INT NOT NULL,
  `decision` VARCHAR(20) NOT NULL,
  `comment` TEXT,
  `from_status` VARCHAR(30),
  `to_status` VARCHAR(30),
  `decided_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`task_id`) REFERENCES `replenishment_tasks` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_replenishment_approvals_org_id` ON `replenishment_approvals` (`org_id`);
CREATE INDEX `ix_replenishment_approvals_task_id` ON `replenishment_approvals` (`task_id`);

-- replenishment_snapshots
CREATE TABLE `replenishment_snapshots` (
  `task_id` INT NOT NULL,
  `stage` VARCHAR(30) NOT NULL,
  `inputs` JSON,
  `calculation` JSON,
  `rules_version` VARCHAR(32),
  `service_level` DOUBLE,
  `data_version` JSON,
  `input_hash` VARCHAR(64),
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`task_id`) REFERENCES `replenishment_tasks` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_replenishment_snapshots_org_id` ON `replenishment_snapshots` (`org_id`);
CREATE INDEX `ix_replenishment_snapshots_task_id` ON `replenishment_snapshots` (`task_id`);

-- replenishment_events
CREATE TABLE `replenishment_events` (
  `plan_id` INT NOT NULL,
  `event_type` VARCHAR(50) NOT NULL,
  `from_status` VARCHAR(50),
  `to_status` VARCHAR(50),
  `operator_id` INT,
  `note` TEXT,
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`plan_id`) REFERENCES `replenishment_plans` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_replenishment_events_org_id` ON `replenishment_events` (`org_id`);
CREATE INDEX `ix_replenishment_events_plan_id` ON `replenishment_events` (`plan_id`);


-- ---------------------------------------------------------------- 客服（M1）
-- customer_conversations
CREATE TABLE `customer_conversations` (
  `buyer_id` VARCHAR(200),
  `buyer_name` VARCHAR(200),
  `platform_id` INT,
  `store_id` INT,
  `channel` VARCHAR(50) NOT NULL,
  `language` VARCHAR(20) NOT NULL,
  `status` VARCHAR(50) NOT NULL,
  `subject` VARCHAR(500),
  `last_message_at` DATETIME(6),
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`store_id`) REFERENCES `stores` (`id`),
  FOREIGN KEY (`platform_id`) REFERENCES `platforms` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_customer_conversations_buyer_id` ON `customer_conversations` (`buyer_id`);
CREATE INDEX `ix_customer_conversations_last_message_at` ON `customer_conversations` (`last_message_at`);
CREATE INDEX `ix_customer_conversations_org_id` ON `customer_conversations` (`org_id`);

-- customer_messages
CREATE TABLE `customer_messages` (
  `conversation_id` INT NOT NULL,
  `sender_type` VARCHAR(20) NOT NULL,
  `content` TEXT NOT NULL,
  `translated_content` TEXT,
  `language` VARCHAR(20),
  `status` VARCHAR(50) NOT NULL,
  `is_ai_draft` TINYINT(1) NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`conversation_id`) REFERENCES `customer_conversations` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_customer_messages_conversation_id` ON `customer_messages` (`conversation_id`);
CREATE INDEX `ix_customer_messages_created_at` ON `customer_messages` (`created_at`);
CREATE INDEX `ix_customer_messages_org_id` ON `customer_messages` (`org_id`);

-- customer_products
CREATE TABLE `customer_products` (
  `conversation_id` INT NOT NULL,
  `product_id` INT,
  `sku_id` INT,
  `order_id` INT,
  `relation_type` VARCHAR(50) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`order_id`) REFERENCES `orders` (`id`),
  FOREIGN KEY (`product_id`) REFERENCES `products` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`sku_id`) REFERENCES `product_skus` (`id`),
  FOREIGN KEY (`conversation_id`) REFERENCES `customer_conversations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_customer_products_conversation_id` ON `customer_products` (`conversation_id`);
CREATE INDEX `ix_customer_products_org_id` ON `customer_products` (`org_id`);

-- customer_tickets
CREATE TABLE `customer_tickets` (
  `conversation_id` INT,
  `order_id` INT,
  `ticket_type` VARCHAR(50) NOT NULL,
  `title` VARCHAR(500) NOT NULL,
  `description` TEXT,
  `amount` DECIMAL(18,2),
  `currency` VARCHAR(10) NOT NULL,
  `status` VARCHAR(50) NOT NULL,
  `verified` TINYINT(1) NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`conversation_id`) REFERENCES `customer_conversations` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`order_id`) REFERENCES `orders` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_customer_tickets_created_at` ON `customer_tickets` (`created_at`);
CREATE INDEX `ix_customer_tickets_org_id` ON `customer_tickets` (`org_id`);

-- customer_ticket_events
CREATE TABLE `customer_ticket_events` (
  `ticket_id` INT NOT NULL,
  `event_type` VARCHAR(50) NOT NULL,
  `from_status` VARCHAR(50),
  `to_status` VARCHAR(50),
  `operator_id` INT,
  `note` TEXT,
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`ticket_id`) REFERENCES `customer_tickets` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_customer_ticket_events_org_id` ON `customer_ticket_events` (`org_id`);
CREATE INDEX `ix_customer_ticket_events_ticket_id` ON `customer_ticket_events` (`ticket_id`);

-- customer_approvals
CREATE TABLE `customer_approvals` (
  `ticket_id` INT NOT NULL,
  `approver_id` INT,
  `decision` VARCHAR(20) NOT NULL,
  `comment` TEXT,
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`ticket_id`) REFERENCES `customer_tickets` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_customer_approvals_org_id` ON `customer_approvals` (`org_id`);
CREATE INDEX `ix_customer_approvals_ticket_id` ON `customer_approvals` (`ticket_id`);

-- customer_knowledge_documents
CREATE TABLE `customer_knowledge_documents` (
  `title` VARCHAR(500) NOT NULL,
  `content` TEXT NOT NULL,
  `doc_type` VARCHAR(50) NOT NULL,
  `product_id` INT,
  `source_object_id` INT,
  `embedding` TEXT,
  `is_active` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`product_id`) REFERENCES `products` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`source_object_id`) REFERENCES `storage_objects` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_customer_knowledge_documents_org_id` ON `customer_knowledge_documents` (`org_id`);


-- ---------------------------------------------------------------- BI 配置（M2/M3）
-- dashboards
CREATE TABLE `dashboards` (
  `name` VARCHAR(300) NOT NULL,
  `description` TEXT,
  `status` VARCHAR(50) NOT NULL,
  `layout` JSON,
  `published_layout` JSON,
  `version` INT NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dashboards_org_id` ON `dashboards` (`org_id`);

-- dashboard_versions
CREATE TABLE `dashboard_versions` (
  `dashboard_id` INT NOT NULL,
  `version` INT NOT NULL,
  `layout_snapshot` JSON,
  `published_by` INT,
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`dashboard_id`) REFERENCES `dashboards` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dashboard_versions_dashboard_id` ON `dashboard_versions` (`dashboard_id`);
CREATE INDEX `ix_dashboard_versions_org_id` ON `dashboard_versions` (`org_id`);

-- dashboard_cards
CREATE TABLE `dashboard_cards` (
  `dashboard_id` INT NOT NULL,
  `card_type` VARCHAR(100) NOT NULL,
  `title` VARCHAR(300) NOT NULL,
  `config` JSON,
  `position_x` INT NOT NULL,
  `position_y` INT NOT NULL,
  `width` INT NOT NULL,
  `height` INT NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`dashboard_id`) REFERENCES `dashboards` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dashboard_cards_dashboard_id` ON `dashboard_cards` (`dashboard_id`);
CREATE INDEX `ix_dashboard_cards_org_id` ON `dashboard_cards` (`org_id`);

-- bi_conversations
CREATE TABLE `bi_conversations` (
  `title` VARCHAR(500),
  `status` VARCHAR(50) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_bi_conversations_org_id` ON `bi_conversations` (`org_id`);

-- bi_conversation_turns
CREATE TABLE `bi_conversation_turns` (
  `conversation_id` INT NOT NULL,
  `role` VARCHAR(20) NOT NULL,
  `content` TEXT NOT NULL,
  `intent` VARCHAR(100),
  `query_plan` JSON,
  `result_summary` TEXT,
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`conversation_id`) REFERENCES `bi_conversations` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_bi_conversation_turns_conversation_id` ON `bi_conversation_turns` (`conversation_id`);
CREATE INDEX `ix_bi_conversation_turns_org_id` ON `bi_conversation_turns` (`org_id`);

-- bi_query_logs
CREATE TABLE `bi_query_logs` (
  `question` TEXT NOT NULL,
  `intent` VARCHAR(100),
  `sql_text` TEXT,
  `row_count` INT,
  `latency_ms` INT,
  `success` TINYINT(1) NOT NULL,
  `error_message` TEXT,
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_bi_query_logs_created_at` ON `bi_query_logs` (`created_at`);
CREATE INDEX `ix_bi_query_logs_org_id` ON `bi_query_logs` (`org_id`);


-- ---------------------------------------------------------------- 内容创作（M7）
-- content_generation_tasks
CREATE TABLE `content_generation_tasks` (
  `product_id` INT,
  `sku_id` INT,
  `task_type` VARCHAR(50) NOT NULL,
  `platform_code` VARCHAR(50),
  `language` VARCHAR(20) NOT NULL,
  `status` VARCHAR(50) NOT NULL,
  `input_params` JSON,
  `model_name` VARCHAR(200),
  `prompt_template` TEXT,
  `workflow_id` INT,
  `async_task_id` INT,
  `error_message` TEXT,
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`sku_id`) REFERENCES `product_skus` (`id`),
  FOREIGN KEY (`product_id`) REFERENCES `products` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`workflow_id`) REFERENCES `content_workflows` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_content_generation_tasks_created_at` ON `content_generation_tasks` (`created_at`);
CREATE INDEX `ix_content_generation_tasks_org_id` ON `content_generation_tasks` (`org_id`);

-- content_generation_results
CREATE TABLE `content_generation_results` (
  `task_id` INT NOT NULL,
  `result_type` VARCHAR(50) NOT NULL,
  `content` TEXT,
  `structured` JSON,
  `model_name` VARCHAR(200),
  `tokens_used` INT,
  `provider` VARCHAR(100),
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`task_id`) REFERENCES `content_generation_tasks` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_content_generation_results_org_id` ON `content_generation_results` (`org_id`);
CREATE INDEX `ix_content_generation_results_task_id` ON `content_generation_results` (`task_id`);

-- content_assets
CREATE TABLE `content_assets` (
  `task_id` INT,
  `asset_type` VARCHAR(50) NOT NULL,
  `file_path` VARCHAR(1000) NOT NULL,
  `file_url` VARCHAR(1000),
  `mime_type` VARCHAR(200),
  `file_size` INT,
  `checksum` VARCHAR(200),
  `generation_params` JSON,
  `is_real_file` TINYINT(1) NOT NULL,
  `storage_object_id` INT,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`task_id`) REFERENCES `content_generation_tasks` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`storage_object_id`) REFERENCES `storage_objects` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_content_assets_org_id` ON `content_assets` (`org_id`);
CREATE INDEX `ix_content_assets_storage_object_id` ON `content_assets` (`storage_object_id`);

-- content_reviews
CREATE TABLE `content_reviews` (
  `task_id` INT NOT NULL,
  `review_type` VARCHAR(50) NOT NULL,
  `status` VARCHAR(50) NOT NULL,
  `issues` JSON,
  `reviewer_id` INT,
  `comment` TEXT,
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`task_id`) REFERENCES `content_generation_tasks` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_content_reviews_org_id` ON `content_reviews` (`org_id`);
CREATE INDEX `ix_content_reviews_task_id` ON `content_reviews` (`task_id`);

-- content_workflows
CREATE TABLE `content_workflows` (
  `name` VARCHAR(300) NOT NULL,
  `workflow_type` VARCHAR(50) NOT NULL,
  `comfyui_workflow_id` VARCHAR(200),
  `config` JSON,
  `is_active` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_content_workflows_org_id` ON `content_workflows` (`org_id`);


-- ---------------------------------------------------------------- 文件元数据（文件体在 MinIO）
-- storage_objects
CREATE TABLE `storage_objects` (
  `bucket_name` VARCHAR(100) NOT NULL,
  `object_key` VARCHAR(1000) NOT NULL,
  `filename` VARCHAR(500) NOT NULL,
  `content_type` VARCHAR(200) NOT NULL,
  `file_size` BIGINT NOT NULL,
  `file_hash` VARCHAR(128) NOT NULL,
  `etag` VARCHAR(128),
  `owner_id` INT,
  `upload_status` VARCHAR(30) NOT NULL,
  `version_no` INT NOT NULL,
  `storage_version` VARCHAR(200),
  `category` VARCHAR(100),
  `object_metadata` JSON,
  `last_error` TEXT,
  `committed_at` DATETIME(6),
  `deleted_at` DATETIME(6),
  `synced_at` DATETIME(6),
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_storage_objects_org_created` ON `storage_objects` (`org_id`, `created_at`);
CREATE INDEX `ix_storage_objects_org_hash` ON `storage_objects` (`org_id`, `file_hash`);
CREATE INDEX `ix_storage_objects_org_status` ON `storage_objects` (`org_id`, `upload_status`);
CREATE INDEX `ix_storage_objects_upload_status` ON `storage_objects` (`upload_status`);
CREATE UNIQUE INDEX `uq_storage_object_bucket_key` ON `storage_objects` (`bucket_name`, `object_key`(618));

-- storage_upload_tasks
CREATE TABLE `storage_upload_tasks` (
  `object_id` INT NOT NULL,
  `upload_id` VARCHAR(200) NOT NULL,
  `total_parts` INT NOT NULL,
  `parts` JSON,
  `status` VARCHAR(30) NOT NULL,
  `retry_count` INT NOT NULL,
  `last_error` TEXT,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`object_id`) REFERENCES `storage_objects` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_storage_upload_tasks_object_id` ON `storage_upload_tasks` (`object_id`);
CREATE INDEX `ix_storage_upload_tasks_org_id` ON `storage_upload_tasks` (`org_id`);

-- storage_access_logs
CREATE TABLE `storage_access_logs` (
  `object_id` INT NOT NULL,
  `user_id` INT,
  `action` VARCHAR(40) NOT NULL,
  `ip` VARCHAR(64),
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`object_id`) REFERENCES `storage_objects` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_storage_access_logs_created_at` ON `storage_access_logs` (`created_at`);
CREATE INDEX `ix_storage_access_logs_object_id` ON `storage_access_logs` (`object_id`);
CREATE INDEX `ix_storage_access_org_created` ON `storage_access_logs` (`org_id`, `created_at`);

-- storage_object_aliases
CREATE TABLE `storage_object_aliases` (
  `storage_object_id` INT NOT NULL,
  `legacy_file_record_id` INT,
  `legacy_path` VARCHAR(1000),
  `is_bridged` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`storage_object_id`) REFERENCES `storage_objects` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_storage_object_aliases_legacy_file_record_id` ON `storage_object_aliases` (`legacy_file_record_id`);
CREATE INDEX `ix_storage_object_aliases_org_id` ON `storage_object_aliases` (`org_id`);
CREATE INDEX `ix_storage_object_aliases_storage_object_id` ON `storage_object_aliases` (`storage_object_id`);

-- file_records
CREATE TABLE `file_records` (
  `filename` VARCHAR(500) NOT NULL,
  `file_path` VARCHAR(1000) NOT NULL,
  `mime_type` VARCHAR(200),
  `file_size` INT,
  `category` VARCHAR(100) NOT NULL,
  `is_public` TINYINT(1) NOT NULL,
  `checksum` VARCHAR(200),
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_file_records_org_id` ON `file_records` (`org_id`);


-- ---------------------------------------------------------------- 知识库文档元数据
-- knowledge_bases
CREATE TABLE `knowledge_bases` (
  `name` VARCHAR(200) NOT NULL,
  `code` VARCHAR(100) NOT NULL,
  `description` TEXT,
  `embedding_model` VARCHAR(100) NOT NULL,
  `embedding_dim` INT NOT NULL,
  `chunk_size` INT NOT NULL,
  `chunk_overlap` INT NOT NULL,
  `is_default` TINYINT(1) NOT NULL,
  `is_active` TINYINT(1) NOT NULL,
  `document_count` INT NOT NULL,
  `chunk_count` INT NOT NULL,
  `created_by` INT,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_knowledge_base_org_code` (`org_id`, `code`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_knowledge_bases_org_default` ON `knowledge_bases` (`org_id`, `is_default`);

-- knowledge_documents
CREATE TABLE `knowledge_documents` (
  `knowledge_base_id` INT NOT NULL,
  `title` VARCHAR(500) NOT NULL,
  `doc_type` VARCHAR(50) NOT NULL,
  `source` VARCHAR(30) NOT NULL,
  `storage_object_id` INT,
  `filename` VARCHAR(500),
  `content_type` VARCHAR(200),
  `byte_size` INT NOT NULL,
  `content_hash` VARCHAR(128),
  `parser` VARCHAR(40),
  `text_length` INT NOT NULL,
  `chunk_count` INT NOT NULL,
  `status` VARCHAR(30) NOT NULL,
  `error_message` TEXT,
  `product_id` INT,
  `metadata_json` JSON,
  `indexed_at` DATETIME(6),
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`storage_object_id`) REFERENCES `storage_objects` (`id`),
  FOREIGN KEY (`knowledge_base_id`) REFERENCES `knowledge_bases` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`product_id`) REFERENCES `products` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_knowledge_documents_knowledge_base_id` ON `knowledge_documents` (`knowledge_base_id`);
CREATE INDEX `ix_knowledge_documents_org_status` ON `knowledge_documents` (`org_id`, `status`);
CREATE INDEX `ix_knowledge_documents_status` ON `knowledge_documents` (`status`);


-- ---------------------------------------------------------------- Agent 运行记录
-- agent_runs
CREATE TABLE `agent_runs` (
  `run_no` VARCHAR(64) NOT NULL,
  `agent_id` VARCHAR(60) NOT NULL,
  `agent_name` VARCHAR(200),
  `action` VARCHAR(60),
  `status` VARCHAR(30) NOT NULL,
  `graph_version` VARCHAR(32) NOT NULL,
  `thread_id` VARCHAR(64),
  `user_id` INT,
  `input_payload` JSON,
  `output` JSON,
  `error_code` VARCHAR(60),
  `error_message` TEXT,
  `nodes_executed` JSON,
  `path_taken` JSON,
  `requires_approval` INT NOT NULL,
  `approval_ref` VARCHAR(120),
  `duration_ms` INT,
  `started_at` DATETIME(6),
  `finished_at` DATETIME(6),
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_agent_runs_agent_id` ON `agent_runs` (`agent_id`);
CREATE INDEX `ix_agent_runs_org_agent_status` ON `agent_runs` (`org_id`, `agent_id`, `status`);
CREATE INDEX `ix_agent_runs_run_no` ON `agent_runs` (`run_no`);
CREATE INDEX `ix_agent_runs_status` ON `agent_runs` (`status`);
CREATE INDEX `ix_agent_runs_thread_id` ON `agent_runs` (`thread_id`);

-- agent_messages
CREATE TABLE `agent_messages` (
  `run_id` INT NOT NULL,
  `role` VARCHAR(20) NOT NULL,
  `content` TEXT NOT NULL,
  `node` VARCHAR(120),
  `step` INT NOT NULL,
  `payload` JSON,
  `token_estimate` INT NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`run_id`) REFERENCES `agent_runs` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_agent_messages_org_id` ON `agent_messages` (`org_id`);
CREATE INDEX `ix_agent_messages_run_step` ON `agent_messages` (`run_id`, `step`);

-- skill_executions
CREATE TABLE `skill_executions` (
  `run_id` INT NOT NULL,
  `skill_id` VARCHAR(100) NOT NULL,
  `skill_name` VARCHAR(200),
  `node_name` VARCHAR(120),
  `step` INT NOT NULL,
  `status` VARCHAR(30) NOT NULL,
  `params` JSON,
  `result` JSON,
  `result_summary` VARCHAR(600),
  `error_message` TEXT,
  `duration_ms` DOUBLE NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`run_id`) REFERENCES `agent_runs` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_skill_executions_org_skill` ON `skill_executions` (`org_id`, `skill_id`);
CREATE INDEX `ix_skill_executions_run_id` ON `skill_executions` (`run_id`);
CREATE INDEX `ix_skill_executions_skill_id` ON `skill_executions` (`skill_id`);


-- ---------------------------------------------------------------- 任务状态（Redis 缓存 + 库内兜底）
-- task_logs
CREATE TABLE `task_logs` (
  `task_id` INT NOT NULL,
  `level` VARCHAR(20) NOT NULL,
  `message` TEXT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`task_id`) REFERENCES `async_tasks` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_task_logs_org_id` ON `task_logs` (`org_id`);
CREATE INDEX `ix_task_logs_task_id` ON `task_logs` (`task_id`);

-- async_tasks
CREATE TABLE `async_tasks` (
  `task_type` VARCHAR(100) NOT NULL,
  `name` VARCHAR(500),
  `status` VARCHAR(50) NOT NULL,
  `progress` INT NOT NULL,
  `payload` JSON,
  `result` JSON,
  `error_message` TEXT,
  `retry_count` INT NOT NULL,
  `max_retries` INT NOT NULL,
  `started_at` DATETIME(6),
  `finished_at` DATETIME(6),
  `created_at` DATETIME(6) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_async_tasks_created_at` ON `async_tasks` (`created_at`);
CREATE INDEX `ix_async_tasks_org_id` ON `async_tasks` (`org_id`);
CREATE INDEX `ix_async_tasks_task_type` ON `async_tasks` (`task_type`);


-- ---------------------------------------------------------------- 全球数据中心（M8）
-- dh_data_pool
CREATE TABLE `dh_data_pool` (
  `code` VARCHAR(40) NOT NULL,
  `name` VARCHAR(120) NOT NULL,
  `pool_type` VARCHAR(20) NOT NULL,
  `description` TEXT,
  `owner` VARCHAR(120),
  `access_scope` VARCHAR(20) NOT NULL,
  `is_active` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_dh_pool_org_code` (`org_id`, `code`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_data_pool_code` ON `dh_data_pool` (`code`);
CREATE INDEX `ix_dh_data_pool_org_id` ON `dh_data_pool` (`org_id`);

-- dh_region
CREATE TABLE `dh_region` (
  `code` VARCHAR(20) NOT NULL,
  `name` VARCHAR(80) NOT NULL,
  `description` TEXT,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_dh_region_org_code` (`org_id`, `code`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_region_code` ON `dh_region` (`code`);
CREATE INDEX `ix_dh_region_org_id` ON `dh_region` (`org_id`);

-- dh_data_country
CREATE TABLE `dh_data_country` (
  `code` VARCHAR(10) NOT NULL,
  `name` VARCHAR(80) NOT NULL,
  `region_id` INT,
  `currency` VARCHAR(10),
  `market_site` VARCHAR(60),
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_dh_country_org_code` (`org_id`, `code`),
  FOREIGN KEY (`region_id`) REFERENCES `dh_region` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_data_country_code` ON `dh_data_country` (`code`);
CREATE INDEX `ix_dh_data_country_org_id` ON `dh_data_country` (`org_id`);
CREATE INDEX `ix_dh_data_country_region_id` ON `dh_data_country` (`region_id`);

-- dh_data_platform
CREATE TABLE `dh_data_platform` (
  `code` VARCHAR(40) NOT NULL,
  `name` VARCHAR(120) NOT NULL,
  `platform_type` VARCHAR(30) NOT NULL,
  `homepage` VARCHAR(300),
  `api_capability` VARCHAR(20) NOT NULL,
  `api_note` TEXT,
  `is_active` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_dh_platform_org_code` (`org_id`, `code`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_data_platform_code` ON `dh_data_platform` (`code`);
CREATE INDEX `ix_dh_data_platform_org_id` ON `dh_data_platform` (`org_id`);

-- dh_data_source
CREATE TABLE `dh_data_source` (
  `code` VARCHAR(60) NOT NULL,
  `name` VARCHAR(200) NOT NULL,
  `pool_id` INT NOT NULL,
  `region_id` INT,
  `country_id` INT,
  `platform_id` INT,
  `access_method` VARCHAR(30) NOT NULL,
  `source_kind` VARCHAR(20) NOT NULL,
  `credibility` DOUBLE NOT NULL,
  `credibility_basis` VARCHAR(300),
  `access_scope` VARCHAR(20) NOT NULL,
  `owner` VARCHAR(120),
  `status` VARCHAR(20) NOT NULL,
  `license_note` TEXT,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_dh_source_org_code` (`org_id`, `code`),
  FOREIGN KEY (`platform_id`) REFERENCES `dh_data_platform` (`id`),
  FOREIGN KEY (`region_id`) REFERENCES `dh_region` (`id`),
  FOREIGN KEY (`pool_id`) REFERENCES `dh_data_pool` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`country_id`) REFERENCES `dh_data_country` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_data_source_access_method` ON `dh_data_source` (`access_method`);
CREATE INDEX `ix_dh_data_source_code` ON `dh_data_source` (`code`);
CREATE INDEX `ix_dh_data_source_country_id` ON `dh_data_source` (`country_id`);
CREATE INDEX `ix_dh_data_source_org_id` ON `dh_data_source` (`org_id`);
CREATE INDEX `ix_dh_data_source_platform_id` ON `dh_data_source` (`platform_id`);
CREATE INDEX `ix_dh_data_source_pool_id` ON `dh_data_source` (`pool_id`);
CREATE INDEX `ix_dh_data_source_region_id` ON `dh_data_source` (`region_id`);

-- dh_data_connector
CREATE TABLE `dh_data_connector` (
  `name` VARCHAR(200) NOT NULL,
  `connector_type` VARCHAR(20) NOT NULL,
  `source_id` INT,
  `platform_id` INT,
  `auth_type` VARCHAR(20) NOT NULL,
  `auth_status` VARCHAR(24) NOT NULL,
  `credential_cipher` TEXT,
  `credential_hint` VARCHAR(120),
  `endpoint` VARCHAR(400),
  `api_scopes` JSON,
  `data_scope` JSON,
  `sync_mode` VARCHAR(20) NOT NULL,
  `sync_frequency` VARCHAR(40),
  `rate_limit_per_min` INT,
  `retry_policy` JSON,
  `cursor` VARCHAR(200),
  `last_sync_at` DATETIME(6),
  `last_sync_status` VARCHAR(20),
  `auth_expire_at` DATETIME(6),
  `notes` TEXT,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_dh_connector_org_name` (`org_id`, `name`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`platform_id`) REFERENCES `dh_data_platform` (`id`),
  FOREIGN KEY (`source_id`) REFERENCES `dh_data_source` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_data_connector_org_id` ON `dh_data_connector` (`org_id`);
CREATE INDEX `ix_dh_data_connector_platform_id` ON `dh_data_connector` (`platform_id`);
CREATE INDEX `ix_dh_data_connector_source_id` ON `dh_data_connector` (`source_id`);

-- dh_sync_task
CREATE TABLE `dh_sync_task` (
  `connector_id` INT NOT NULL,
  `sync_type` VARCHAR(20) NOT NULL,
  `status` VARCHAR(20) NOT NULL,
  `pulled_rows` INT NOT NULL,
  `created_rows` INT NOT NULL,
  `updated_rows` INT NOT NULL,
  `skipped_rows` INT NOT NULL,
  `cursor_from` VARCHAR(200),
  `cursor_to` VARCHAR(200),
  `started_at` DATETIME(6),
  `finished_at` DATETIME(6),
  `log` JSON,
  `error` TEXT,
  `blocked_reason` TEXT,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`connector_id`) REFERENCES `dh_data_connector` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_sync_task_connector_id` ON `dh_sync_task` (`connector_id`);
CREATE INDEX `ix_dh_sync_task_org_id` ON `dh_sync_task` (`org_id`);

-- dh_crawl_task
CREATE TABLE `dh_crawl_task` (
  `name` VARCHAR(200) NOT NULL,
  `source_id` INT,
  `platform_id` INT,
  `target_url` VARCHAR(500) NOT NULL,
  `url_pattern` VARCHAR(300),
  `rule` JSON,
  `fields` JSON,
  `frequency` VARCHAR(40) NOT NULL,
  `concurrency` INT NOT NULL,
  `rate_limit_per_min` INT NOT NULL,
  `login_state` VARCHAR(24) NOT NULL,
  `respect_robots` TINYINT(1) NOT NULL,
  `compliance_note` TEXT,
  `queue_state` VARCHAR(20) NOT NULL,
  `status` VARCHAR(20) NOT NULL,
  `last_run_at` DATETIME(6),
  `next_run_at` DATETIME(6),
  `last_result` JSON,
  `quality_score` DOUBLE,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`platform_id`) REFERENCES `dh_data_platform` (`id`),
  FOREIGN KEY (`source_id`) REFERENCES `dh_data_source` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_crawl_task_org_id` ON `dh_crawl_task` (`org_id`);
CREATE INDEX `ix_dh_crawl_task_platform_id` ON `dh_crawl_task` (`platform_id`);
CREATE INDEX `ix_dh_crawl_task_source_id` ON `dh_crawl_task` (`source_id`);

-- dh_crawl_record
CREATE TABLE `dh_crawl_record` (
  `crawl_task_id` INT NOT NULL,
  `url` VARCHAR(500) NOT NULL,
  `http_status` INT,
  `fetched_at` DATETIME(6),
  `raw_html_object_id` INT,
  `parsed_fields` JSON,
  `raw_values` JSON,
  `quality_flags` JSON,
  `source_time` DATETIME(6),
  `note` TEXT,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`raw_html_object_id`) REFERENCES `storage_objects` (`id`),
  FOREIGN KEY (`crawl_task_id`) REFERENCES `dh_crawl_task` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_crawl_record_crawl_task_id` ON `dh_crawl_record` (`crawl_task_id`);
CREATE INDEX `ix_dh_crawl_record_org_id` ON `dh_crawl_record` (`org_id`);

-- dh_dataset
CREATE TABLE `dh_dataset` (
  `dataset_code` VARCHAR(80) NOT NULL,
  `dataset_name` VARCHAR(200) NOT NULL,
  `dataset_description` TEXT,
  `data_pool_id` INT NOT NULL,
  `region_id` INT,
  `country_id` INT,
  `platform_id` INT,
  `source_id` INT,
  `data_type` VARCHAR(40) NOT NULL,
  `dataset_owner` VARCHAR(120),
  `tenant_id` VARCHAR(60),
  `access_scope` VARCHAR(20) NOT NULL,
  `schema_version` VARCHAR(20) NOT NULL,
  `dataset_version` INT NOT NULL,
  `update_strategy` VARCHAR(20) NOT NULL,
  `quality_status` VARCHAR(20) NOT NULL,
  `is_test_data` TINYINT(1) NOT NULL,
  `field_schema` JSON,
  `storage_object_id` INT,
  `source_note` TEXT,
  `uploaded_by` INT,
  `uploaded_at` DATETIME(6),
  `row_count` INT NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_dh_dataset_code` (`org_id`, `dataset_code`),
  FOREIGN KEY (`country_id`) REFERENCES `dh_data_country` (`id`),
  FOREIGN KEY (`data_pool_id`) REFERENCES `dh_data_pool` (`id`),
  FOREIGN KEY (`storage_object_id`) REFERENCES `storage_objects` (`id`),
  FOREIGN KEY (`platform_id`) REFERENCES `dh_data_platform` (`id`),
  FOREIGN KEY (`region_id`) REFERENCES `dh_region` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`source_id`) REFERENCES `dh_data_source` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_dataset_data_pool_id` ON `dh_dataset` (`data_pool_id`);
CREATE INDEX `ix_dh_dataset_dataset_code` ON `dh_dataset` (`dataset_code`);
CREATE INDEX `ix_dh_dataset_org_id` ON `dh_dataset` (`org_id`);
CREATE INDEX `ix_dh_dataset_source_id` ON `dh_dataset` (`source_id`);
CREATE INDEX `ix_dh_dataset_tenant_id` ON `dh_dataset` (`tenant_id`);

-- dh_dataset_version
CREATE TABLE `dh_dataset_version` (
  `dataset_id` INT NOT NULL,
  `version` INT NOT NULL,
  `schema_version` VARCHAR(20),
  `storage_object_id` INT,
  `import_task_id` INT,
  `row_count` INT NOT NULL,
  `change_summary` JSON,
  `is_test_data` TINYINT(1) NOT NULL,
  `note` TEXT,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_dh_dataset_version` (`dataset_id`, `version`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`storage_object_id`) REFERENCES `storage_objects` (`id`),
  FOREIGN KEY (`dataset_id`) REFERENCES `dh_dataset` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_dataset_version_dataset_id` ON `dh_dataset_version` (`dataset_id`);
CREATE INDEX `ix_dh_dataset_version_org_id` ON `dh_dataset_version` (`org_id`);

-- dh_import_task
CREATE TABLE `dh_import_task` (
  `batch_no` VARCHAR(60) NOT NULL,
  `dataset_id` INT,
  `data_source_id` INT,
  `pool_id` INT,
  `import_type` VARCHAR(20) NOT NULL,
  `file_name` VARCHAR(300),
  `file_ext` VARCHAR(20),
  `file_size` INT,
  `file_md5` VARCHAR(64),
  `storage_object_id` INT,
  `encoding` VARCHAR(30),
  `sheet_name` VARCHAR(120),
  `status` VARCHAR(24) NOT NULL,
  `total_rows` INT NOT NULL,
  `success_rows` INT NOT NULL,
  `failed_rows` INT NOT NULL,
  `duplicate_rows` INT NOT NULL,
  `mapping_version` VARCHAR(20) NOT NULL,
  `idempotency_key` VARCHAR(120),
  `detected_headers` JSON,
  `parse_meta` JSON,
  `report` JSON,
  `error_summary` JSON,
  `duplicate_of_task_id` INT,
  `started_at` DATETIME(6),
  `finished_at` DATETIME(6),
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`dataset_id`) REFERENCES `dh_dataset` (`id`),
  FOREIGN KEY (`pool_id`) REFERENCES `dh_data_pool` (`id`),
  FOREIGN KEY (`data_source_id`) REFERENCES `dh_data_source` (`id`),
  FOREIGN KEY (`storage_object_id`) REFERENCES `storage_objects` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_import_task_batch_no` ON `dh_import_task` (`batch_no`);
CREATE INDEX `ix_dh_import_task_dataset_id` ON `dh_import_task` (`dataset_id`);
CREATE INDEX `ix_dh_import_task_file_md5` ON `dh_import_task` (`file_md5`);
CREATE INDEX `ix_dh_import_task_idempotency_key` ON `dh_import_task` (`idempotency_key`);
CREATE INDEX `ix_dh_import_task_org_id` ON `dh_import_task` (`org_id`);

-- dh_import_mapping
CREATE TABLE `dh_import_mapping` (
  `import_task_id` INT,
  `dataset_id` INT,
  `source_field` VARCHAR(200) NOT NULL,
  `target_field` VARCHAR(120),
  `transform` VARCHAR(60),
  `required` TINYINT(1) NOT NULL,
  `sample_value` VARCHAR(300),
  `mapping_version` VARCHAR(20) NOT NULL,
  `is_template` TINYINT(1) NOT NULL,
  `target_type` VARCHAR(20),
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`import_task_id`) REFERENCES `dh_import_task` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`dataset_id`) REFERENCES `dh_dataset` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_import_mapping_dataset_id` ON `dh_import_mapping` (`dataset_id`);
CREATE INDEX `ix_dh_import_mapping_import_task_id` ON `dh_import_mapping` (`import_task_id`);
CREATE INDEX `ix_dh_import_mapping_org_id` ON `dh_import_mapping` (`org_id`);

-- dh_import_error
CREATE TABLE `dh_import_error` (
  `import_task_id` INT NOT NULL,
  `row_no` INT NOT NULL,
  `column_name` VARCHAR(120),
  `error_code` VARCHAR(60) NOT NULL,
  `error_message` TEXT,
  `severity` VARCHAR(20) NOT NULL,
  `raw_row` JSON,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`import_task_id`) REFERENCES `dh_import_task` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_import_error_import_task_id` ON `dh_import_error` (`import_task_id`);
CREATE INDEX `ix_dh_import_error_org_id` ON `dh_import_error` (`org_id`);

-- dh_raw_data_asset
CREATE TABLE `dh_raw_data_asset` (
  `asset_type` VARCHAR(24) NOT NULL,
  `pool_id` INT,
  `source_id` INT,
  `dataset_id` INT,
  `import_task_id` INT,
  `connector_id` INT,
  `crawl_task_id` INT,
  `storage_object_id` INT,
  `file_name` VARCHAR(300),
  `md5` VARCHAR(64),
  `size_bytes` INT,
  `captured_at` DATETIME(6),
  `source_url` VARCHAR(500),
  `payload_meta` JSON,
  `row_count` INT,
  `is_test_data` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`dataset_id`) REFERENCES `dh_dataset` (`id`),
  FOREIGN KEY (`pool_id`) REFERENCES `dh_data_pool` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`crawl_task_id`) REFERENCES `dh_crawl_task` (`id`),
  FOREIGN KEY (`import_task_id`) REFERENCES `dh_import_task` (`id`),
  FOREIGN KEY (`source_id`) REFERENCES `dh_data_source` (`id`),
  FOREIGN KEY (`storage_object_id`) REFERENCES `storage_objects` (`id`),
  FOREIGN KEY (`connector_id`) REFERENCES `dh_data_connector` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_raw_data_asset_dataset_id` ON `dh_raw_data_asset` (`dataset_id`);
CREATE INDEX `ix_dh_raw_data_asset_import_task_id` ON `dh_raw_data_asset` (`import_task_id`);
CREATE INDEX `ix_dh_raw_data_asset_md5` ON `dh_raw_data_asset` (`md5`);
CREATE INDEX `ix_dh_raw_data_asset_org_id` ON `dh_raw_data_asset` (`org_id`);
CREATE INDEX `ix_dh_raw_data_asset_pool_id` ON `dh_raw_data_asset` (`pool_id`);
CREATE INDEX `ix_dh_raw_data_asset_source_id` ON `dh_raw_data_asset` (`source_id`);

-- dh_std_record
CREATE TABLE `dh_std_record` (
  `dataset_id` INT,
  `import_task_id` INT,
  `raw_asset_id` INT,
  `row_no` INT NOT NULL,
  `status` VARCHAR(20) NOT NULL,
  `error_reason` TEXT,
  `std_fields` JSON,
  `dedupe_key` VARCHAR(200),
  `dedupe_of_id` INT,
  `pool_id` INT,
  `country_code` VARCHAR(10),
  `platform_code` VARCHAR(40),
  `access_method` VARCHAR(30),
  `quality_flags` JSON,
  `lineage_id` INT,
  `unified_product_id` INT,
  `is_test_data` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`dataset_id`) REFERENCES `dh_dataset` (`id`),
  FOREIGN KEY (`pool_id`) REFERENCES `dh_data_pool` (`id`),
  FOREIGN KEY (`import_task_id`) REFERENCES `dh_import_task` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`raw_asset_id`) REFERENCES `dh_raw_data_asset` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_std_record_dataset_id` ON `dh_std_record` (`dataset_id`);
CREATE INDEX `ix_dh_std_record_dedupe_key` ON `dh_std_record` (`dedupe_key`);
CREATE INDEX `ix_dh_std_record_import_task_id` ON `dh_std_record` (`import_task_id`);
CREATE INDEX `ix_dh_std_record_org_id` ON `dh_std_record` (`org_id`);
CREATE INDEX `ix_dh_std_record_pool_id` ON `dh_std_record` (`pool_id`);
CREATE INDEX `ix_dh_std_record_raw_asset_id` ON `dh_std_record` (`raw_asset_id`);

-- dh_unified_product
CREATE TABLE `dh_unified_product` (
  `unified_code` VARCHAR(80) NOT NULL,
  `global_product_id` INT,
  `source_id` INT,
  `dataset_id` INT,
  `std_record_id` INT,
  `pool_id` INT,
  `region_code` VARCHAR(20),
  `country_code` VARCHAR(10),
  `platform_code` VARCHAR(40),
  `access_method` VARCHAR(30),
  `record_type` VARCHAR(20) NOT NULL,
  `title` VARCHAR(600),
  `brand` VARCHAR(200),
  `category` VARCHAR(120),
  `model` VARCHAR(120),
  `spec` VARCHAR(300),
  `bundle_pieces` INT,
  `gtin` VARCHAR(40),
  `external_id` VARCHAR(80),
  `sku_code` VARCHAR(80),
  `price` DECIMAL(18,4),
  `currency` VARCHAR(10),
  `price_cny` DECIMAL(18,4),
  `fx_rate` DECIMAL(18,8),
  `supplier_name` VARCHAR(200),
  `moq` INT,
  `url` VARCHAR(500),
  `image_url` VARCHAR(500),
  `observed_at` DATETIME(6),
  `data_quality_score` DOUBLE,
  `quality_status` VARCHAR(20) NOT NULL,
  `has_missing_fields` TINYINT(1) NOT NULL,
  `is_zero_value` JSON,
  `lineage_id` INT,
  `is_test_data` TINYINT(1) NOT NULL,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`pool_id`) REFERENCES `dh_data_pool` (`id`),
  FOREIGN KEY (`dataset_id`) REFERENCES `dh_dataset` (`id`),
  FOREIGN KEY (`global_product_id`) REFERENCES `dh_product_identity` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`std_record_id`) REFERENCES `dh_std_record` (`id`),
  FOREIGN KEY (`source_id`) REFERENCES `dh_data_source` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_unified_product_country_code` ON `dh_unified_product` (`country_code`);
CREATE INDEX `ix_dh_unified_product_external_id` ON `dh_unified_product` (`external_id`);
CREATE INDEX `ix_dh_unified_product_global_product_id` ON `dh_unified_product` (`global_product_id`);
CREATE INDEX `ix_dh_unified_product_org_id` ON `dh_unified_product` (`org_id`);
CREATE INDEX `ix_dh_unified_product_platform_code` ON `dh_unified_product` (`platform_code`);
CREATE INDEX `ix_dh_unified_product_pool_id` ON `dh_unified_product` (`pool_id`);
CREATE INDEX `ix_dh_unified_product_source_id` ON `dh_unified_product` (`source_id`);
CREATE INDEX `ix_dh_unified_product_unified_code` ON `dh_unified_product` (`unified_code`);

-- dh_data_quality_report
CREATE TABLE `dh_data_quality_report` (
  `scope_type` VARCHAR(20) NOT NULL,
  `scope_id` INT NOT NULL,
  `dataset_id` INT,
  `overall_score` DOUBLE,
  `status` VARCHAR(20) NOT NULL,
  `dimensions` JSON,
  `metrics` JSON,
  `issues` JSON,
  `rule_version` VARCHAR(20) NOT NULL,
  `checked_at` DATETIME(6),
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`dataset_id`) REFERENCES `dh_dataset` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_data_quality_report_dataset_id` ON `dh_data_quality_report` (`dataset_id`);
CREATE INDEX `ix_dh_data_quality_report_org_id` ON `dh_data_quality_report` (`org_id`);
CREATE INDEX `ix_dh_data_quality_report_scope_id` ON `dh_data_quality_report` (`scope_id`);

-- dh_product_identity
CREATE TABLE `dh_product_identity` (
  `global_product_id` VARCHAR(60) NOT NULL,
  `identity_type` VARCHAR(20) NOT NULL,
  `spu_code` VARCHAR(80),
  `sku_code` VARCHAR(80),
  `title` VARCHAR(600),
  `brand` VARCHAR(200),
  `model` VARCHAR(120),
  `category` VARCHAR(120),
  `gtin` VARCHAR(40),
  `bundle_pieces` INT,
  `status` VARCHAR(20) NOT NULL,
  `canonical` TINYINT(1) NOT NULL,
  `merged_into` VARCHAR(60),
  `note` TEXT,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_dh_identity_gid` (`org_id`, `global_product_id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_product_identity_global_product_id` ON `dh_product_identity` (`global_product_id`);
CREATE INDEX `ix_dh_product_identity_org_id` ON `dh_product_identity` (`org_id`);

-- dh_product_source_mapping
CREATE TABLE `dh_product_source_mapping` (
  `global_product_id` VARCHAR(60) NOT NULL,
  `identity_id` INT,
  `unified_product_id` INT,
  `source_id` INT,
  `pool_id` INT,
  `country_code` VARCHAR(10),
  `platform_code` VARCHAR(40),
  `external_id` VARCHAR(80),
  `external_sku` VARCHAR(80),
  `match_method` VARCHAR(30) NOT NULL,
  `match_status` VARCHAR(24) NOT NULL,
  `confidence` DOUBLE,
  `evidence` JSON,
  `confirmed_by` INT,
  `confirmed_at` DATETIME(6),
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`source_id`) REFERENCES `dh_data_source` (`id`),
  FOREIGN KEY (`identity_id`) REFERENCES `dh_product_identity` (`id`),
  FOREIGN KEY (`pool_id`) REFERENCES `dh_data_pool` (`id`),
  FOREIGN KEY (`unified_product_id`) REFERENCES `dh_unified_product` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_mapping_gid_status` ON `dh_product_source_mapping` (`global_product_id`, `match_status`);
CREATE INDEX `ix_dh_product_source_mapping_external_id` ON `dh_product_source_mapping` (`external_id`);
CREATE INDEX `ix_dh_product_source_mapping_org_id` ON `dh_product_source_mapping` (`org_id`);
CREATE INDEX `ix_dh_product_source_mapping_unified_product_id` ON `dh_product_source_mapping` (`unified_product_id`);

-- dh_data_lineage
CREATE TABLE `dh_data_lineage` (
  `entity_type` VARCHAR(30) NOT NULL,
  `entity_id` INT NOT NULL,
  `dataset_id` INT,
  `dataset_version` INT,
  `source_id` INT,
  `import_task_id` INT,
  `raw_asset_id` INT,
  `mapping_version` VARCHAR(20),
  `cleaning_task` VARCHAR(80),
  `quality_report_id` INT,
  `pool_code` VARCHAR(40),
  `region_code` VARCHAR(20),
  `country_code` VARCHAR(10),
  `platform_code` VARCHAR(40),
  `access_method` VARCHAR(30),
  `collected_at` DATETIME(6),
  `chain` JSON,
  `consumed_by` JSON,
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`raw_asset_id`) REFERENCES `dh_raw_data_asset` (`id`),
  FOREIGN KEY (`source_id`) REFERENCES `dh_data_source` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`import_task_id`) REFERENCES `dh_import_task` (`id`),
  FOREIGN KEY (`dataset_id`) REFERENCES `dh_dataset` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_data_lineage_dataset_id` ON `dh_data_lineage` (`dataset_id`);
CREATE INDEX `ix_dh_data_lineage_entity_id` ON `dh_data_lineage` (`entity_id`);
CREATE INDEX `ix_dh_data_lineage_org_id` ON `dh_data_lineage` (`org_id`);
CREATE INDEX `ix_dh_data_lineage_source_id` ON `dh_data_lineage` (`source_id`);

-- dh_data_permission
CREATE TABLE `dh_data_permission` (
  `dataset_id` INT,
  `pool_id` INT,
  `subject_type` VARCHAR(20) NOT NULL,
  `subject_id` VARCHAR(80),
  `subject_name` VARCHAR(200),
  `access_level` VARCHAR(20) NOT NULL,
  `reason` VARCHAR(300),
  `granted_by` INT,
  `expire_at` DATETIME(6),
  `id` INT NOT NULL AUTO_INCREMENT,
  `org_id` INT NOT NULL,
  `created_at` DATETIME(6) NOT NULL,
  `updated_at` DATETIME(6) NOT NULL,
  `created_by` INT,
  `updated_by` INT,
  PRIMARY KEY (`id`),
  FOREIGN KEY (`dataset_id`) REFERENCES `dh_dataset` (`id`),
  FOREIGN KEY (`org_id`) REFERENCES `organizations` (`id`),
  FOREIGN KEY (`pool_id`) REFERENCES `dh_data_pool` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX `ix_dh_data_permission_dataset_id` ON `dh_data_permission` (`dataset_id`);
CREATE INDEX `ix_dh_data_permission_org_id` ON `dh_data_permission` (`org_id`);
CREATE INDEX `ix_dh_data_permission_pool_id` ON `dh_data_permission` (`pool_id`);

SET FOREIGN_KEY_CHECKS = 1;