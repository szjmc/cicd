BEGIN;

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL, 
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> 79970dda66c7

CREATE TABLE organizations (
    id SERIAL NOT NULL, 
    name VARCHAR(200) NOT NULL, 
    code VARCHAR(100) NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE UNIQUE INDEX ix_organizations_code ON organizations (code);

CREATE TABLE permissions (
    id SERIAL NOT NULL, 
    code VARCHAR(200) NOT NULL, 
    name VARCHAR(200) NOT NULL, 
    resource VARCHAR(100), 
    action VARCHAR(50), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE UNIQUE INDEX ix_permissions_code ON permissions (code);

CREATE TABLE async_tasks (
    task_type VARCHAR(100) NOT NULL, 
    name VARCHAR(500), 
    status VARCHAR(50) NOT NULL, 
    progress INTEGER NOT NULL, 
    payload JSON, 
    result JSON, 
    error_message TEXT, 
    retry_count INTEGER NOT NULL, 
    max_retries INTEGER NOT NULL, 
    started_at TIMESTAMP WITH TIME ZONE, 
    finished_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_async_tasks_created_at ON async_tasks (created_at);

CREATE INDEX ix_async_tasks_id ON async_tasks (id);

CREATE INDEX ix_async_tasks_org_id ON async_tasks (org_id);

CREATE INDEX ix_async_tasks_task_type ON async_tasks (task_type);

CREATE TABLE audit_logs (
    id SERIAL NOT NULL, 
    org_id INTEGER, 
    user_id INTEGER, 
    action VARCHAR(100) NOT NULL, 
    resource VARCHAR(200), 
    resource_id VARCHAR(100), 
    detail VARCHAR(2000), 
    ip_address VARCHAR(50), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_audit_logs_created_at ON audit_logs (created_at);

CREATE INDEX ix_audit_logs_org_id ON audit_logs (org_id);

CREATE INDEX ix_audit_logs_user_id ON audit_logs (user_id);

CREATE TABLE bi_conversations (
    title VARCHAR(500), 
    status VARCHAR(50) NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_bi_conversations_id ON bi_conversations (id);

CREATE INDEX ix_bi_conversations_org_id ON bi_conversations (org_id);

CREATE TABLE bi_metric_definitions (
    metric_code VARCHAR(100) NOT NULL, 
    metric_name VARCHAR(300) NOT NULL, 
    description TEXT, 
    formula TEXT, 
    unit VARCHAR(50), 
    is_active BOOLEAN NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_bi_metric_definitions_id ON bi_metric_definitions (id);

CREATE INDEX ix_bi_metric_definitions_org_id ON bi_metric_definitions (org_id);

CREATE TABLE bi_query_logs (
    question TEXT NOT NULL, 
    intent VARCHAR(100), 
    sql_text TEXT, 
    row_count INTEGER, 
    latency_ms INTEGER, 
    success BOOLEAN NOT NULL, 
    error_message TEXT, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_bi_query_logs_created_at ON bi_query_logs (created_at);

CREATE INDEX ix_bi_query_logs_id ON bi_query_logs (id);

CREATE INDEX ix_bi_query_logs_org_id ON bi_query_logs (org_id);

CREATE TABLE content_workflows (
    name VARCHAR(300) NOT NULL, 
    workflow_type VARCHAR(50) NOT NULL, 
    comfyui_workflow_id VARCHAR(200), 
    config JSON, 
    is_active BOOLEAN NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_content_workflows_id ON content_workflows (id);

CREATE INDEX ix_content_workflows_org_id ON content_workflows (org_id);

CREATE TABLE dashboards (
    name VARCHAR(300) NOT NULL, 
    description TEXT, 
    status VARCHAR(50) NOT NULL, 
    layout JSON, 
    published_layout JSON, 
    version INTEGER NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_dashboards_id ON dashboards (id);

CREATE INDEX ix_dashboards_org_id ON dashboards (org_id);

CREATE TABLE external_connections (
    name VARCHAR(200) NOT NULL, 
    connector_type VARCHAR(100) NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    config JSON, 
    last_sync_at TIMESTAMP WITH TIME ZONE, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_external_connections_id ON external_connections (id);

CREATE INDEX ix_external_connections_org_id ON external_connections (org_id);

CREATE TABLE file_records (
    filename VARCHAR(500) NOT NULL, 
    file_path VARCHAR(1000) NOT NULL, 
    mime_type VARCHAR(200), 
    file_size INTEGER, 
    category VARCHAR(100) NOT NULL, 
    is_public BOOLEAN NOT NULL, 
    checksum VARCHAR(200), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_file_records_id ON file_records (id);

CREATE INDEX ix_file_records_org_id ON file_records (org_id);

CREATE TABLE forecast_model_definitions (
    code VARCHAR(100) NOT NULL, 
    name VARCHAR(200) NOT NULL, 
    model_type VARCHAR(50) NOT NULL, 
    version VARCHAR(50) NOT NULL, 
    is_enabled BOOLEAN NOT NULL, 
    config JSON, 
    description TEXT, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_forecast_model_definitions_id ON forecast_model_definitions (id);

CREATE INDEX ix_forecast_model_definitions_org_id ON forecast_model_definitions (org_id);

CREATE TABLE login_logs (
    id SERIAL NOT NULL, 
    org_id INTEGER, 
    user_id INTEGER, 
    username VARCHAR(100), 
    success BOOLEAN NOT NULL, 
    ip_address VARCHAR(50), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_login_logs_created_at ON login_logs (created_at);

CREATE INDEX ix_login_logs_org_id ON login_logs (org_id);

CREATE INDEX ix_login_logs_user_id ON login_logs (user_id);

CREATE TABLE platforms (
    name VARCHAR(100) NOT NULL, 
    code VARCHAR(50) NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    CONSTRAINT uq_platform_org_code UNIQUE (org_id, code)
);

CREATE INDEX ix_platforms_id ON platforms (id);

CREATE INDEX ix_platforms_org_id ON platforms (org_id);

CREATE TABLE product_research_profiles (
    name VARCHAR(500) NOT NULL, 
    category VARCHAR(200), 
    target_platform VARCHAR(100), 
    target_market VARCHAR(100), 
    status VARCHAR(50) NOT NULL, 
    notes TEXT, 
    data_source VARCHAR(50) NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_product_research_profiles_id ON product_research_profiles (id);

CREATE INDEX ix_product_research_profiles_org_id ON product_research_profiles (org_id);

CREATE TABLE products (
    name VARCHAR(500) NOT NULL, 
    brand VARCHAR(200), 
    category VARCHAR(200), 
    description TEXT, 
    data_source VARCHAR(50) NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_products_id ON products (id);

CREATE INDEX ix_products_org_id ON products (org_id);

CREATE TABLE roles (
    id SERIAL NOT NULL, 
    org_id INTEGER, 
    name VARCHAR(100) NOT NULL, 
    code VARCHAR(100) NOT NULL, 
    description VARCHAR(500), 
    is_system BOOLEAN NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_roles_code ON roles (code);

CREATE INDEX ix_roles_org_id ON roles (org_id);

CREATE TABLE users (
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    username VARCHAR(100) NOT NULL, 
    email VARCHAR(200), 
    password_hash VARCHAR(500) NOT NULL, 
    display_name VARCHAR(200), 
    is_active BOOLEAN NOT NULL, 
    last_login_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    CONSTRAINT uq_users_org_username UNIQUE (org_id, username)
);

CREATE INDEX ix_users_org_id ON users (org_id);

CREATE INDEX ix_users_username ON users (username);

CREATE TABLE bi_conversation_turns (
    conversation_id INTEGER NOT NULL, 
    role VARCHAR(20) NOT NULL, 
    content TEXT NOT NULL, 
    intent VARCHAR(100), 
    query_plan JSON, 
    result_summary TEXT, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(conversation_id) REFERENCES bi_conversations (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_bi_conversation_turns_conversation_id ON bi_conversation_turns (conversation_id);

CREATE INDEX ix_bi_conversation_turns_id ON bi_conversation_turns (id);

CREATE INDEX ix_bi_conversation_turns_org_id ON bi_conversation_turns (org_id);

CREATE TABLE customer_knowledge_documents (
    title VARCHAR(500) NOT NULL, 
    content TEXT NOT NULL, 
    doc_type VARCHAR(50) NOT NULL, 
    product_id INTEGER, 
    embedding TEXT, 
    is_active BOOLEAN NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(product_id) REFERENCES products (id)
);

CREATE INDEX ix_customer_knowledge_documents_id ON customer_knowledge_documents (id);

CREATE INDEX ix_customer_knowledge_documents_org_id ON customer_knowledge_documents (org_id);

CREATE TABLE dashboard_cards (
    dashboard_id INTEGER NOT NULL, 
    card_type VARCHAR(100) NOT NULL, 
    title VARCHAR(300) NOT NULL, 
    config JSON, 
    position_x INTEGER NOT NULL, 
    position_y INTEGER NOT NULL, 
    width INTEGER NOT NULL, 
    height INTEGER NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(dashboard_id) REFERENCES dashboards (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_dashboard_cards_dashboard_id ON dashboard_cards (dashboard_id);

CREATE INDEX ix_dashboard_cards_id ON dashboard_cards (id);

CREATE INDEX ix_dashboard_cards_org_id ON dashboard_cards (org_id);

CREATE TABLE dashboard_versions (
    dashboard_id INTEGER NOT NULL, 
    version INTEGER NOT NULL, 
    layout_snapshot JSON, 
    published_by INTEGER, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(dashboard_id) REFERENCES dashboards (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_dashboard_versions_dashboard_id ON dashboard_versions (dashboard_id);

CREATE INDEX ix_dashboard_versions_id ON dashboard_versions (id);

CREATE INDEX ix_dashboard_versions_org_id ON dashboard_versions (org_id);

CREATE TABLE external_sync_logs (
    connection_id INTEGER NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    records_fetched INTEGER NOT NULL, 
    message TEXT, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(connection_id) REFERENCES external_connections (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_external_sync_logs_connection_id ON external_sync_logs (connection_id);

CREATE INDEX ix_external_sync_logs_id ON external_sync_logs (id);

CREATE INDEX ix_external_sync_logs_org_id ON external_sync_logs (org_id);

CREATE TABLE forecast_runs (
    model_id INTEGER NOT NULL, 
    horizon_days INTEGER NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    input_start TIMESTAMP WITH TIME ZONE, 
    input_end TIMESTAMP WITH TIME ZONE, 
    task_id INTEGER, 
    error_message TEXT, 
    metrics JSON, 
    model_version VARCHAR(50), 
    started_at TIMESTAMP WITH TIME ZONE, 
    finished_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(model_id) REFERENCES forecast_model_definitions (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_forecast_runs_id ON forecast_runs (id);

CREATE INDEX ix_forecast_runs_model_id ON forecast_runs (model_id);

CREATE INDEX ix_forecast_runs_org_id ON forecast_runs (org_id);

CREATE TABLE product_research_sources (
    profile_id INTEGER NOT NULL, 
    source_type VARCHAR(50) NOT NULL, 
    source_name VARCHAR(300) NOT NULL, 
    reference VARCHAR(500), 
    fetched_at TIMESTAMP WITH TIME ZONE, 
    confidence FLOAT, 
    payload JSON, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(profile_id) REFERENCES product_research_profiles (id)
);

CREATE INDEX ix_product_research_sources_id ON product_research_sources (id);

CREATE INDEX ix_product_research_sources_org_id ON product_research_sources (org_id);

CREATE INDEX ix_product_research_sources_profile_id ON product_research_sources (profile_id);

CREATE TABLE product_reviews (
    profile_id INTEGER NOT NULL, 
    reviewer_id INTEGER, 
    decision VARCHAR(50) NOT NULL, 
    comment TEXT, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(profile_id) REFERENCES product_research_profiles (id)
);

CREATE INDEX ix_product_reviews_id ON product_reviews (id);

CREATE INDEX ix_product_reviews_org_id ON product_reviews (org_id);

CREATE INDEX ix_product_reviews_profile_id ON product_reviews (profile_id);

CREATE TABLE product_selection_results (
    profile_id INTEGER NOT NULL, 
    total_score FLOAT NOT NULL, 
    score_breakdown JSON, 
    competition_score FLOAT, 
    profit_score FLOAT, 
    trend_score FLOAT, 
    estimated_cost FLOAT, 
    estimated_profit FLOAT, 
    currency VARCHAR(10) NOT NULL, 
    recommendation VARCHAR(50), 
    has_unknown_cost BOOLEAN NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(profile_id) REFERENCES product_research_profiles (id)
);

CREATE INDEX ix_product_selection_results_id ON product_selection_results (id);

CREATE INDEX ix_product_selection_results_org_id ON product_selection_results (org_id);

CREATE INDEX ix_product_selection_results_profile_id ON product_selection_results (profile_id);

CREATE TABLE product_skus (
    product_id INTEGER NOT NULL, 
    sku_code VARCHAR(200) NOT NULL, 
    title VARCHAR(500), 
    cost_price FLOAT, 
    sale_price FLOAT, 
    currency VARCHAR(10) NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(product_id) REFERENCES products (id), 
    CONSTRAINT uq_sku_org_code UNIQUE (org_id, sku_code)
);

CREATE INDEX ix_product_skus_id ON product_skus (id);

CREATE INDEX ix_product_skus_org_id ON product_skus (org_id);

CREATE INDEX ix_product_skus_product_id ON product_skus (product_id);

CREATE TABLE product_test_decisions (
    profile_id INTEGER NOT NULL, 
    decision VARCHAR(50) NOT NULL, 
    reason TEXT, 
    decided_by INTEGER, 
    decided_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(profile_id) REFERENCES product_research_profiles (id)
);

CREATE INDEX ix_product_test_decisions_id ON product_test_decisions (id);

CREATE INDEX ix_product_test_decisions_org_id ON product_test_decisions (org_id);

CREATE INDEX ix_product_test_decisions_profile_id ON product_test_decisions (profile_id);

CREATE TABLE product_weekly_facts (
    profile_id INTEGER NOT NULL, 
    week_start TIMESTAMP WITH TIME ZONE NOT NULL, 
    net_sales_qty INTEGER NOT NULL, 
    net_revenue FLOAT NOT NULL, 
    gross_profit FLOAT, 
    competition_index FLOAT, 
    trend_score FLOAT, 
    currency VARCHAR(10) NOT NULL, 
    data_source VARCHAR(50) NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(profile_id) REFERENCES product_research_profiles (id)
);

CREATE INDEX ix_product_weekly_facts_id ON product_weekly_facts (id);

CREATE INDEX ix_product_weekly_facts_org_id ON product_weekly_facts (org_id);

CREATE INDEX ix_product_weekly_facts_profile_id ON product_weekly_facts (profile_id);

CREATE TABLE role_permissions (
    id SERIAL NOT NULL, 
    role_id INTEGER NOT NULL, 
    permission_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(permission_id) REFERENCES permissions (id), 
    FOREIGN KEY(role_id) REFERENCES roles (id), 
    CONSTRAINT uq_role_permission UNIQUE (role_id, permission_id)
);

CREATE INDEX ix_role_permissions_permission_id ON role_permissions (permission_id);

CREATE INDEX ix_role_permissions_role_id ON role_permissions (role_id);

CREATE TABLE stores (
    platform_id INTEGER, 
    name VARCHAR(200) NOT NULL, 
    code VARCHAR(100) NOT NULL, 
    region VARCHAR(100), 
    is_active BOOLEAN NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(platform_id) REFERENCES platforms (id), 
    CONSTRAINT uq_store_org_code UNIQUE (org_id, code)
);

CREATE INDEX ix_stores_id ON stores (id);

CREATE INDEX ix_stores_org_id ON stores (org_id);

CREATE TABLE task_logs (
    task_id INTEGER NOT NULL, 
    level VARCHAR(20) NOT NULL, 
    message TEXT NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(task_id) REFERENCES async_tasks (id)
);

CREATE INDEX ix_task_logs_id ON task_logs (id);

CREATE INDEX ix_task_logs_org_id ON task_logs (org_id);

CREATE INDEX ix_task_logs_task_id ON task_logs (task_id);

CREATE TABLE user_roles (
    id SERIAL NOT NULL, 
    user_id INTEGER NOT NULL, 
    role_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(role_id) REFERENCES roles (id), 
    FOREIGN KEY(user_id) REFERENCES users (id), 
    CONSTRAINT uq_user_role UNIQUE (user_id, role_id)
);

CREATE INDEX ix_user_roles_role_id ON user_roles (role_id);

CREATE INDEX ix_user_roles_user_id ON user_roles (user_id);

CREATE TABLE content_generation_tasks (
    product_id INTEGER, 
    sku_id INTEGER, 
    task_type VARCHAR(50) NOT NULL, 
    platform_code VARCHAR(50), 
    language VARCHAR(20) NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    input_params JSON, 
    model_name VARCHAR(200), 
    prompt_template TEXT, 
    workflow_id INTEGER, 
    async_task_id INTEGER, 
    error_message TEXT, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(product_id) REFERENCES products (id), 
    FOREIGN KEY(sku_id) REFERENCES product_skus (id), 
    FOREIGN KEY(workflow_id) REFERENCES content_workflows (id)
);

CREATE INDEX ix_content_generation_tasks_created_at ON content_generation_tasks (created_at);

CREATE INDEX ix_content_generation_tasks_id ON content_generation_tasks (id);

CREATE INDEX ix_content_generation_tasks_org_id ON content_generation_tasks (org_id);

CREATE TABLE customer_conversations (
    buyer_id VARCHAR(200), 
    buyer_name VARCHAR(200), 
    platform_id INTEGER, 
    store_id INTEGER, 
    channel VARCHAR(50) NOT NULL, 
    language VARCHAR(20) NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    subject VARCHAR(500), 
    last_message_at TIMESTAMP WITH TIME ZONE, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(platform_id) REFERENCES platforms (id), 
    FOREIGN KEY(store_id) REFERENCES stores (id)
);

CREATE INDEX ix_customer_conversations_buyer_id ON customer_conversations (buyer_id);

CREATE INDEX ix_customer_conversations_id ON customer_conversations (id);

CREATE INDEX ix_customer_conversations_last_message_at ON customer_conversations (last_message_at);

CREATE INDEX ix_customer_conversations_org_id ON customer_conversations (org_id);

CREATE TABLE demand_profiles (
    sku_id INTEGER NOT NULL, 
    name VARCHAR(300), 
    min_history_days INTEGER NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(sku_id) REFERENCES product_skus (id)
);

CREATE INDEX ix_demand_profiles_id ON demand_profiles (id);

CREATE INDEX ix_demand_profiles_org_id ON demand_profiles (org_id);

CREATE INDEX ix_demand_profiles_sku_id ON demand_profiles (sku_id);

CREATE TABLE forecast_evaluations (
    run_id INTEGER NOT NULL, 
    sku_id INTEGER, 
    wape FLOAT, 
    mae FLOAT, 
    rmse FLOAT, 
    mape FLOAT, 
    bias FLOAT, 
    holdout_start TIMESTAMP WITH TIME ZONE, 
    holdout_end TIMESTAMP WITH TIME ZONE, 
    sample_size INTEGER, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(run_id) REFERENCES forecast_runs (id), 
    FOREIGN KEY(sku_id) REFERENCES product_skus (id)
);

CREATE INDEX ix_forecast_evaluations_id ON forecast_evaluations (id);

CREATE INDEX ix_forecast_evaluations_org_id ON forecast_evaluations (org_id);

CREATE INDEX ix_forecast_evaluations_run_id ON forecast_evaluations (run_id);

CREATE TABLE forecast_results (
    run_id INTEGER NOT NULL, 
    sku_id INTEGER NOT NULL, 
    forecast_date TIMESTAMP WITH TIME ZONE NOT NULL, 
    predicted_qty FLOAT NOT NULL, 
    lower_bound FLOAT, 
    upper_bound FLOAT, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(run_id) REFERENCES forecast_runs (id), 
    FOREIGN KEY(sku_id) REFERENCES product_skus (id)
);

CREATE INDEX ix_forecast_results_id ON forecast_results (id);

CREATE INDEX ix_forecast_results_org_id ON forecast_results (org_id);

CREATE INDEX ix_forecast_results_run_id ON forecast_results (run_id);

CREATE INDEX ix_forecast_results_sku_id ON forecast_results (sku_id);

CREATE TABLE inventory_positions (
    sku_id INTEGER NOT NULL, 
    store_id INTEGER, 
    on_hand INTEGER NOT NULL, 
    in_transit INTEGER NOT NULL, 
    committed INTEGER NOT NULL, 
    safety_stock INTEGER NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(sku_id) REFERENCES product_skus (id), 
    FOREIGN KEY(store_id) REFERENCES stores (id), 
    CONSTRAINT uq_inventory_sku_store UNIQUE (org_id, sku_id, store_id)
);

CREATE INDEX ix_inventory_positions_id ON inventory_positions (id);

CREATE INDEX ix_inventory_positions_org_id ON inventory_positions (org_id);

CREATE INDEX ix_inventory_positions_sku_id ON inventory_positions (sku_id);

CREATE TABLE inventory_transactions (
    sku_id INTEGER NOT NULL, 
    store_id INTEGER, 
    tx_type VARCHAR(50) NOT NULL, 
    quantity INTEGER NOT NULL, 
    ref_no VARCHAR(200), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(sku_id) REFERENCES product_skus (id), 
    FOREIGN KEY(store_id) REFERENCES stores (id)
);

CREATE INDEX ix_inventory_transactions_created_at ON inventory_transactions (created_at);

CREATE INDEX ix_inventory_transactions_id ON inventory_transactions (id);

CREATE INDEX ix_inventory_transactions_org_id ON inventory_transactions (org_id);

CREATE INDEX ix_inventory_transactions_sku_id ON inventory_transactions (sku_id);

CREATE TABLE orders (
    order_no VARCHAR(200) NOT NULL, 
    platform_id INTEGER, 
    store_id INTEGER, 
    status VARCHAR(50) NOT NULL, 
    total_amount FLOAT NOT NULL, 
    currency VARCHAR(10) NOT NULL, 
    ordered_at TIMESTAMP WITH TIME ZONE, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(platform_id) REFERENCES platforms (id), 
    FOREIGN KEY(store_id) REFERENCES stores (id), 
    CONSTRAINT uq_order_org_no UNIQUE (org_id, order_no)
);

CREATE INDEX ix_orders_id ON orders (id);

CREATE INDEX ix_orders_order_no ON orders (order_no);

CREATE INDEX ix_orders_ordered_at ON orders (ordered_at);

CREATE INDEX ix_orders_org_id ON orders (org_id);

CREATE TABLE replenishment_cost_cards (
    sku_id INTEGER NOT NULL, 
    supplier_name VARCHAR(300), 
    unit_cost FLOAT, 
    currency VARCHAR(10) NOT NULL, 
    lead_time_days INTEGER NOT NULL, 
    moq INTEGER NOT NULL, 
    logistics_cost_per_unit FLOAT NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(sku_id) REFERENCES product_skus (id)
);

CREATE INDEX ix_replenishment_cost_cards_id ON replenishment_cost_cards (id);

CREATE INDEX ix_replenishment_cost_cards_org_id ON replenishment_cost_cards (org_id);

CREATE INDEX ix_replenishment_cost_cards_sku_id ON replenishment_cost_cards (sku_id);

CREATE TABLE replenishment_plans (
    plan_no VARCHAR(100) NOT NULL, 
    plan_type VARCHAR(50) NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    sku_id INTEGER NOT NULL, 
    store_id INTEGER, 
    forecast_run_id INTEGER, 
    suggested_qty INTEGER NOT NULL, 
    suggested_amount FLOAT NOT NULL, 
    currency VARCHAR(10) NOT NULL, 
    calculation_snapshot JSON, 
    warnings JSON, 
    idempotency_key VARCHAR(200), 
    submitted_by INTEGER, 
    approved_by INTEGER, 
    approved_at TIMESTAMP WITH TIME ZONE, 
    rejection_reason TEXT, 
    ai_note TEXT, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(forecast_run_id) REFERENCES forecast_runs (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(sku_id) REFERENCES product_skus (id), 
    FOREIGN KEY(store_id) REFERENCES stores (id)
);

CREATE INDEX ix_replenishment_plans_created_at ON replenishment_plans (created_at);

CREATE INDEX ix_replenishment_plans_id ON replenishment_plans (id);

CREATE INDEX ix_replenishment_plans_idempotency_key ON replenishment_plans (idempotency_key);

CREATE INDEX ix_replenishment_plans_org_id ON replenishment_plans (org_id);

CREATE INDEX ix_replenishment_plans_plan_no ON replenishment_plans (plan_no);

CREATE INDEX ix_replenishment_plans_sku_id ON replenishment_plans (sku_id);

CREATE TABLE content_assets (
    task_id INTEGER, 
    asset_type VARCHAR(50) NOT NULL, 
    file_path VARCHAR(1000) NOT NULL, 
    file_url VARCHAR(1000), 
    mime_type VARCHAR(200), 
    file_size INTEGER, 
    checksum VARCHAR(200), 
    generation_params JSON, 
    is_real_file BOOLEAN NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(task_id) REFERENCES content_generation_tasks (id)
);

CREATE INDEX ix_content_assets_id ON content_assets (id);

CREATE INDEX ix_content_assets_org_id ON content_assets (org_id);

CREATE TABLE content_generation_results (
    task_id INTEGER NOT NULL, 
    result_type VARCHAR(50) NOT NULL, 
    content TEXT, 
    structured JSON, 
    model_name VARCHAR(200), 
    tokens_used INTEGER, 
    provider VARCHAR(100), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(task_id) REFERENCES content_generation_tasks (id)
);

CREATE INDEX ix_content_generation_results_id ON content_generation_results (id);

CREATE INDEX ix_content_generation_results_org_id ON content_generation_results (org_id);

CREATE INDEX ix_content_generation_results_task_id ON content_generation_results (task_id);

CREATE TABLE content_reviews (
    task_id INTEGER NOT NULL, 
    review_type VARCHAR(50) NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    issues JSON, 
    reviewer_id INTEGER, 
    comment TEXT, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(task_id) REFERENCES content_generation_tasks (id)
);

CREATE INDEX ix_content_reviews_id ON content_reviews (id);

CREATE INDEX ix_content_reviews_org_id ON content_reviews (org_id);

CREATE INDEX ix_content_reviews_task_id ON content_reviews (task_id);

CREATE TABLE customer_messages (
    conversation_id INTEGER NOT NULL, 
    sender_type VARCHAR(20) NOT NULL, 
    content TEXT NOT NULL, 
    translated_content TEXT, 
    language VARCHAR(20), 
    status VARCHAR(50) NOT NULL, 
    is_ai_draft BOOLEAN NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(conversation_id) REFERENCES customer_conversations (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_customer_messages_conversation_id ON customer_messages (conversation_id);

CREATE INDEX ix_customer_messages_created_at ON customer_messages (created_at);

CREATE INDEX ix_customer_messages_id ON customer_messages (id);

CREATE INDEX ix_customer_messages_org_id ON customer_messages (org_id);

CREATE TABLE customer_products (
    conversation_id INTEGER NOT NULL, 
    product_id INTEGER, 
    sku_id INTEGER, 
    order_id INTEGER, 
    relation_type VARCHAR(50) NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(conversation_id) REFERENCES customer_conversations (id), 
    FOREIGN KEY(order_id) REFERENCES orders (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(product_id) REFERENCES products (id), 
    FOREIGN KEY(sku_id) REFERENCES product_skus (id)
);

CREATE INDEX ix_customer_products_conversation_id ON customer_products (conversation_id);

CREATE INDEX ix_customer_products_id ON customer_products (id);

CREATE INDEX ix_customer_products_org_id ON customer_products (org_id);

CREATE TABLE customer_tickets (
    conversation_id INTEGER, 
    order_id INTEGER, 
    ticket_type VARCHAR(50) NOT NULL, 
    title VARCHAR(500) NOT NULL, 
    description TEXT, 
    amount FLOAT, 
    currency VARCHAR(10) NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    verified BOOLEAN NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(conversation_id) REFERENCES customer_conversations (id), 
    FOREIGN KEY(order_id) REFERENCES orders (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_customer_tickets_created_at ON customer_tickets (created_at);

CREATE INDEX ix_customer_tickets_id ON customer_tickets (id);

CREATE INDEX ix_customer_tickets_org_id ON customer_tickets (org_id);

CREATE TABLE order_items (
    order_id INTEGER NOT NULL, 
    sku_id INTEGER, 
    product_id INTEGER, 
    quantity INTEGER NOT NULL, 
    unit_price FLOAT NOT NULL, 
    cost_price FLOAT, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(order_id) REFERENCES orders (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(product_id) REFERENCES products (id), 
    FOREIGN KEY(sku_id) REFERENCES product_skus (id)
);

CREATE INDEX ix_order_items_id ON order_items (id);

CREATE INDEX ix_order_items_order_id ON order_items (order_id);

CREATE INDEX ix_order_items_org_id ON order_items (org_id);

CREATE TABLE purchase_orders (
    po_no VARCHAR(100) NOT NULL, 
    plan_id INTEGER, 
    supplier_name VARCHAR(300), 
    sku_id INTEGER, 
    quantity INTEGER NOT NULL, 
    unit_cost FLOAT, 
    total_amount FLOAT, 
    currency VARCHAR(10) NOT NULL, 
    status VARCHAR(50) NOT NULL, 
    evidence_url VARCHAR(500), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(plan_id) REFERENCES replenishment_plans (id), 
    FOREIGN KEY(sku_id) REFERENCES product_skus (id)
);

CREATE INDEX ix_purchase_orders_id ON purchase_orders (id);

CREATE INDEX ix_purchase_orders_org_id ON purchase_orders (org_id);

CREATE INDEX ix_purchase_orders_po_no ON purchase_orders (po_no);

CREATE TABLE replenishment_events (
    plan_id INTEGER NOT NULL, 
    event_type VARCHAR(50) NOT NULL, 
    from_status VARCHAR(50), 
    to_status VARCHAR(50), 
    operator_id INTEGER, 
    note TEXT, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(plan_id) REFERENCES replenishment_plans (id)
);

CREATE INDEX ix_replenishment_events_id ON replenishment_events (id);

CREATE INDEX ix_replenishment_events_org_id ON replenishment_events (org_id);

CREATE INDEX ix_replenishment_events_plan_id ON replenishment_events (plan_id);

CREATE TABLE customer_approvals (
    ticket_id INTEGER NOT NULL, 
    approver_id INTEGER, 
    decision VARCHAR(20) NOT NULL, 
    comment TEXT, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(ticket_id) REFERENCES customer_tickets (id)
);

CREATE INDEX ix_customer_approvals_id ON customer_approvals (id);

CREATE INDEX ix_customer_approvals_org_id ON customer_approvals (org_id);

CREATE INDEX ix_customer_approvals_ticket_id ON customer_approvals (ticket_id);

CREATE TABLE customer_ticket_events (
    ticket_id INTEGER NOT NULL, 
    event_type VARCHAR(50) NOT NULL, 
    from_status VARCHAR(50), 
    to_status VARCHAR(50), 
    operator_id INTEGER, 
    note TEXT, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(ticket_id) REFERENCES customer_tickets (id)
);

CREATE INDEX ix_customer_ticket_events_id ON customer_ticket_events (id);

CREATE INDEX ix_customer_ticket_events_org_id ON customer_ticket_events (org_id);

CREATE INDEX ix_customer_ticket_events_ticket_id ON customer_ticket_events (ticket_id);

CREATE TABLE inbound_inspections (
    po_id INTEGER NOT NULL, 
    inspected_qty INTEGER NOT NULL, 
    passed_qty INTEGER NOT NULL, 
    failed_qty INTEGER NOT NULL, 
    result VARCHAR(50) NOT NULL, 
    evidence_url VARCHAR(500), 
    note TEXT, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(po_id) REFERENCES purchase_orders (id)
);

CREATE INDEX ix_inbound_inspections_id ON inbound_inspections (id);

CREATE INDEX ix_inbound_inspections_org_id ON inbound_inspections (org_id);

CREATE INDEX ix_inbound_inspections_po_id ON inbound_inspections (po_id);

CREATE TABLE shipment_records (
    po_id INTEGER NOT NULL, 
    tracking_no VARCHAR(200), 
    carrier VARCHAR(200), 
    shipped_at TIMESTAMP WITH TIME ZONE, 
    eta TIMESTAMP WITH TIME ZONE, 
    status VARCHAR(50) NOT NULL, 
    evidence_url VARCHAR(500), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(po_id) REFERENCES purchase_orders (id)
);

CREATE INDEX ix_shipment_records_id ON shipment_records (id);

CREATE INDEX ix_shipment_records_org_id ON shipment_records (org_id);

CREATE INDEX ix_shipment_records_po_id ON shipment_records (po_id);

INSERT INTO alembic_version (version_num) VALUES ('79970dda66c7') RETURNING alembic_version.version_num;

-- Running upgrade 79970dda66c7 -> 150fda59b16b

CREATE TABLE outbox_dead_letters (
    event_id INTEGER NOT NULL, 
    event_type VARCHAR(100) NOT NULL, 
    payload JSON, 
    attempt_count INTEGER NOT NULL, 
    last_error TEXT, 
    replayed INTEGER NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_outbox_dead_letters_event_id ON outbox_dead_letters (event_id);

CREATE INDEX ix_outbox_dead_letters_id ON outbox_dead_letters (id);

CREATE INDEX ix_outbox_dead_letters_org_id ON outbox_dead_letters (org_id);

CREATE TABLE outbox_events (
    event_type VARCHAR(100) NOT NULL, 
    aggregate_type VARCHAR(100) NOT NULL, 
    aggregate_id VARCHAR(100) NOT NULL, 
    payload JSON, 
    status VARCHAR(30) NOT NULL, 
    attempt_count INTEGER NOT NULL, 
    max_attempts INTEGER NOT NULL, 
    next_run_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    last_error TEXT, 
    idempotency_key VARCHAR(200) NOT NULL, 
    processed_at TIMESTAMP WITH TIME ZONE, 
    duration_ms INTEGER, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_outbox_events_event_type ON outbox_events (event_type);

CREATE INDEX ix_outbox_events_id ON outbox_events (id);

CREATE INDEX ix_outbox_events_org_id ON outbox_events (org_id);

CREATE INDEX ix_outbox_events_status ON outbox_events (status);

CREATE INDEX ix_outbox_org_type ON outbox_events (org_id, event_type);

CREATE INDEX ix_outbox_status_next_run ON outbox_events (status, next_run_at);

CREATE UNIQUE INDEX uq_outbox_idempotency_key ON outbox_events (idempotency_key);

CREATE TABLE storage_objects (
    bucket_name VARCHAR(100) NOT NULL, 
    object_key VARCHAR(1000) NOT NULL, 
    filename VARCHAR(500) NOT NULL, 
    content_type VARCHAR(200) NOT NULL, 
    file_size BIGINT NOT NULL, 
    file_hash VARCHAR(128) NOT NULL, 
    etag VARCHAR(128), 
    owner_id INTEGER, 
    upload_status VARCHAR(30) NOT NULL, 
    version_no INTEGER NOT NULL, 
    storage_version VARCHAR(200), 
    category VARCHAR(100), 
    object_metadata JSON, 
    last_error TEXT, 
    committed_at TIMESTAMP WITH TIME ZONE, 
    deleted_at TIMESTAMP WITH TIME ZONE, 
    synced_at TIMESTAMP WITH TIME ZONE, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_storage_objects_id ON storage_objects (id);

CREATE INDEX ix_storage_objects_org_created ON storage_objects (org_id, created_at);

CREATE INDEX ix_storage_objects_org_hash ON storage_objects (org_id, file_hash);

CREATE INDEX ix_storage_objects_org_id ON storage_objects (org_id);

CREATE INDEX ix_storage_objects_org_status ON storage_objects (org_id, upload_status);

CREATE INDEX ix_storage_objects_upload_status ON storage_objects (upload_status);

CREATE UNIQUE INDEX uq_storage_object_bucket_key ON storage_objects (bucket_name, object_key);

CREATE TABLE storage_access_logs (
    object_id INTEGER NOT NULL, 
    user_id INTEGER, 
    action VARCHAR(40) NOT NULL, 
    ip VARCHAR(64), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(object_id) REFERENCES storage_objects (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_storage_access_logs_created_at ON storage_access_logs (created_at);

CREATE INDEX ix_storage_access_logs_id ON storage_access_logs (id);

CREATE INDEX ix_storage_access_logs_object_id ON storage_access_logs (object_id);

CREATE INDEX ix_storage_access_logs_org_id ON storage_access_logs (org_id);

CREATE INDEX ix_storage_access_org_created ON storage_access_logs (org_id, created_at);

CREATE TABLE storage_object_aliases (
    storage_object_id INTEGER NOT NULL, 
    legacy_file_record_id INTEGER, 
    legacy_path VARCHAR(1000), 
    is_bridged BOOLEAN NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(storage_object_id) REFERENCES storage_objects (id)
);

CREATE INDEX ix_storage_object_aliases_id ON storage_object_aliases (id);

CREATE INDEX ix_storage_object_aliases_legacy_file_record_id ON storage_object_aliases (legacy_file_record_id);

CREATE INDEX ix_storage_object_aliases_org_id ON storage_object_aliases (org_id);

CREATE INDEX ix_storage_object_aliases_storage_object_id ON storage_object_aliases (storage_object_id);

CREATE TABLE storage_upload_tasks (
    object_id INTEGER NOT NULL, 
    upload_id VARCHAR(200) NOT NULL, 
    total_parts INTEGER NOT NULL, 
    parts JSON, 
    status VARCHAR(30) NOT NULL, 
    retry_count INTEGER NOT NULL, 
    last_error TEXT, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(object_id) REFERENCES storage_objects (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_storage_upload_tasks_id ON storage_upload_tasks (id);

CREATE INDEX ix_storage_upload_tasks_object_id ON storage_upload_tasks (object_id);

CREATE INDEX ix_storage_upload_tasks_org_id ON storage_upload_tasks (org_id);

-- skipped legacy file_records -> storage_objects backfill (offline mode);

UPDATE alembic_version SET version_num='150fda59b16b' WHERE alembic_version.version_num = '79970dda66c7';

-- Running upgrade 150fda59b16b -> 64c8e67132af

CREATE TABLE suppliers (
    supplier_code VARCHAR(100) NOT NULL, 
    name VARCHAR(300) NOT NULL, 
    contact_name VARCHAR(100), 
    contact_phone VARCHAR(100), 
    contact_email VARCHAR(200), 
    lead_time_days INTEGER NOT NULL, 
    moq INTEGER NOT NULL, 
    case_pack_qty INTEGER NOT NULL, 
    monthly_capacity INTEGER NOT NULL, 
    currency VARCHAR(10) NOT NULL, 
    payment_terms VARCHAR(200), 
    status VARCHAR(30) NOT NULL, 
    rating FLOAT, 
    data_source VARCHAR(30) NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    CONSTRAINT uq_supplier_org_code UNIQUE (org_id, supplier_code)
);

CREATE INDEX ix_suppliers_id ON suppliers (id);

CREATE INDEX ix_suppliers_org_id ON suppliers (org_id);

CREATE INDEX ix_suppliers_org_status ON suppliers (org_id, status);

CREATE TABLE warehouses (
    warehouse_code VARCHAR(100) NOT NULL, 
    name VARCHAR(200) NOT NULL, 
    region VARCHAR(100), 
    address VARCHAR(500), 
    capacity_units INTEGER NOT NULL, 
    is_default BOOLEAN NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    CONSTRAINT uq_warehouse_org_code UNIQUE (org_id, warehouse_code)
);

CREATE INDEX ix_warehouses_id ON warehouses (id);

CREATE INDEX ix_warehouses_org_id ON warehouses (org_id);

CREATE TABLE order_sync_logs (
    source VARCHAR(50) NOT NULL, 
    store_id INTEGER, 
    cursor VARCHAR(200), 
    window_start TIMESTAMP WITH TIME ZONE, 
    window_end TIMESTAMP WITH TIME ZONE, 
    fetched INTEGER NOT NULL, 
    inserted INTEGER NOT NULL, 
    updated INTEGER NOT NULL, 
    skipped INTEGER NOT NULL, 
    failed INTEGER NOT NULL, 
    status VARCHAR(30) NOT NULL, 
    message TEXT, 
    data_source VARCHAR(30) NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(store_id) REFERENCES stores (id)
);

CREATE INDEX ix_order_sync_logs_id ON order_sync_logs (id);

CREATE INDEX ix_order_sync_logs_org_id ON order_sync_logs (org_id);

CREATE INDEX ix_order_sync_org_created ON order_sync_logs (org_id, created_at);

CREATE INDEX ix_order_sync_org_status ON order_sync_logs (org_id, status);

CREATE TABLE sku_daily_sales (
    store_id INTEGER NOT NULL, 
    sku_id INTEGER NOT NULL, 
    sales_date DATE NOT NULL, 
    gross_qty INTEGER NOT NULL, 
    return_qty INTEGER NOT NULL, 
    net_qty INTEGER NOT NULL, 
    gross_revenue FLOAT NOT NULL, 
    net_revenue FLOAT NOT NULL, 
    currency VARCHAR(10) NOT NULL, 
    stockout_flag BOOLEAN NOT NULL, 
    promotion_flag BOOLEAN NOT NULL, 
    price FLOAT, 
    quality_flag VARCHAR(30) NOT NULL, 
    is_outlier BOOLEAN NOT NULL, 
    data_version VARCHAR(64), 
    data_source VARCHAR(30) NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(sku_id) REFERENCES product_skus (id), 
    FOREIGN KEY(store_id) REFERENCES stores (id), 
    CONSTRAINT uq_daily_sales_org_store_sku_date UNIQUE (org_id, store_id, sku_id, sales_date)
);

CREATE INDEX ix_daily_sales_org_date ON sku_daily_sales (org_id, sales_date);

CREATE INDEX ix_daily_sales_org_sku_date ON sku_daily_sales (org_id, sku_id, sales_date);

CREATE INDEX ix_sku_daily_sales_id ON sku_daily_sales (id);

CREATE INDEX ix_sku_daily_sales_org_id ON sku_daily_sales (org_id);

CREATE INDEX ix_sku_daily_sales_sales_date ON sku_daily_sales (sales_date);

CREATE INDEX ix_sku_daily_sales_sku_id ON sku_daily_sales (sku_id);

CREATE INDEX ix_sku_daily_sales_store_id ON sku_daily_sales (store_id);

CREATE TABLE supplier_skus (
    supplier_id INTEGER NOT NULL, 
    sku_id INTEGER NOT NULL, 
    unit_cost FLOAT NOT NULL, 
    currency VARCHAR(10) NOT NULL, 
    moq INTEGER NOT NULL, 
    case_pack_qty INTEGER NOT NULL, 
    lead_time_days INTEGER NOT NULL, 
    is_primary BOOLEAN NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(sku_id) REFERENCES product_skus (id), 
    FOREIGN KEY(supplier_id) REFERENCES suppliers (id), 
    CONSTRAINT uq_supplier_sku UNIQUE (org_id, supplier_id, sku_id)
);

CREATE INDEX ix_supplier_skus_id ON supplier_skus (id);

CREATE INDEX ix_supplier_skus_org_id ON supplier_skus (org_id);

CREATE INDEX ix_supplier_skus_sku_id ON supplier_skus (sku_id);

CREATE INDEX ix_supplier_skus_supplier_id ON supplier_skus (supplier_id);

CREATE TABLE inbound_records (
    purchase_order_id INTEGER NOT NULL, 
    sku_id INTEGER, 
    received_qty INTEGER NOT NULL, 
    rejected_qty INTEGER NOT NULL, 
    inspection_object_id INTEGER, 
    inspection_note TEXT, 
    received_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(inspection_object_id) REFERENCES storage_objects (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(purchase_order_id) REFERENCES purchase_orders (id), 
    FOREIGN KEY(sku_id) REFERENCES product_skus (id)
);

CREATE INDEX ix_inbound_records_id ON inbound_records (id);

CREATE INDEX ix_inbound_records_org_id ON inbound_records (org_id);

CREATE INDEX ix_inbound_records_purchase_order_id ON inbound_records (purchase_order_id);

CREATE INDEX ix_inbound_records_sku_id ON inbound_records (sku_id);

CREATE TABLE purchase_order_items (
    purchase_order_id INTEGER NOT NULL, 
    sku_id INTEGER NOT NULL, 
    quantity INTEGER NOT NULL, 
    unit_cost FLOAT NOT NULL, 
    amount FLOAT NOT NULL, 
    currency VARCHAR(10) NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(purchase_order_id) REFERENCES purchase_orders (id), 
    FOREIGN KEY(sku_id) REFERENCES product_skus (id)
);

CREATE INDEX ix_purchase_order_items_id ON purchase_order_items (id);

CREATE INDEX ix_purchase_order_items_org_id ON purchase_order_items (org_id);

CREATE INDEX ix_purchase_order_items_purchase_order_id ON purchase_order_items (purchase_order_id);

CREATE INDEX ix_purchase_order_items_sku_id ON purchase_order_items (sku_id);

ALTER TABLE content_assets ADD COLUMN storage_object_id INTEGER;

CREATE INDEX ix_content_assets_storage_object_id ON content_assets (storage_object_id);

ALTER TABLE inventory_positions ADD COLUMN warehouse_id INTEGER;

ALTER TABLE inventory_positions ADD COLUMN version INTEGER DEFAULT '1' NOT NULL;

CREATE INDEX ix_inventory_org_warehouse ON inventory_positions (org_id, warehouse_id);

CREATE INDEX ix_inventory_positions_warehouse_id ON inventory_positions (warehouse_id);

ALTER TABLE purchase_orders ADD COLUMN supplier_id INTEGER;

ALTER TABLE purchase_orders ADD COLUMN evidence_object_id INTEGER;

CREATE INDEX ix_purchase_orders_supplier_id ON purchase_orders (supplier_id);

ALTER TABLE replenishment_cost_cards ADD COLUMN supplier_id INTEGER;

ALTER TABLE replenishment_cost_cards ADD COLUMN evidence_object_id INTEGER;

CREATE INDEX ix_replenishment_cost_cards_supplier_id ON replenishment_cost_cards (supplier_id);

-- skipped default-warehouse backfill (offline mode);

CREATE VIEW skus AS SELECT * FROM product_skus;

UPDATE alembic_version SET version_num='64c8e67132af' WHERE alembic_version.version_num = '150fda59b16b';

-- Running upgrade 64c8e67132af -> 48e82813776b

ALTER TABLE orders ADD COLUMN version INTEGER DEFAULT '1' NOT NULL;

ALTER TABLE orders ADD COLUMN data_source VARCHAR(30) DEFAULT 'INTERNAL' NOT NULL;

CREATE INDEX ix_orders_org_status_ordered ON orders (org_id, status, ordered_at);

UPDATE alembic_version SET version_num='48e82813776b' WHERE alembic_version.version_num = '64c8e67132af';

-- Running upgrade 48e82813776b -> 9e5b7d80f654

ALTER TABLE customer_knowledge_documents ADD COLUMN source_object_id INTEGER;

CREATE INDEX ix_knowledge_org_source_object ON customer_knowledge_documents (org_id, source_object_id);

UPDATE alembic_version SET version_num='9e5b7d80f654' WHERE alembic_version.version_num = '48e82813776b';

-- Running upgrade 9e5b7d80f654 -> 4f9f897fce3e

CREATE TABLE forecast_model_versions (
    model_id INTEGER, 
    algorithm VARCHAR(60) NOT NULL, 
    model_version VARCHAR(60) NOT NULL, 
    feature_version VARCHAR(32) NOT NULL, 
    training_start_date DATE, 
    training_end_date DATE, 
    training_rows INTEGER, 
    evaluation_metrics JSON, 
    artifact_bucket VARCHAR(100), 
    artifact_key VARCHAR(500), 
    artifact_hash VARCHAR(128), 
    artifact_format VARCHAR(30), 
    artifact_size INTEGER, 
    storage_object_id INTEGER, 
    dependency_lock JSON, 
    status VARCHAR(30) NOT NULL, 
    published_at TIMESTAMP WITH TIME ZONE, 
    offline_at TIMESTAMP WITH TIME ZONE, 
    rollback_of INTEGER, 
    note TEXT, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    CONSTRAINT pk_forecast_model_versions PRIMARY KEY (id), 
    CONSTRAINT fk_forecast_model_versions_model_id_forecast_model_definitions FOREIGN KEY(model_id) REFERENCES forecast_model_definitions (id), 
    CONSTRAINT fk_forecast_model_versions_org_id_organizations FOREIGN KEY(org_id) REFERENCES organizations (id), 
    CONSTRAINT fk_forecast_model_versions_storage_object_id_storage_objects FOREIGN KEY(storage_object_id) REFERENCES storage_objects (id), 
    CONSTRAINT uq_forecast_model_version_scope UNIQUE (org_id, algorithm, model_version)
);

CREATE INDEX ix_forecast_model_versions_algorithm ON forecast_model_versions (algorithm);

CREATE INDEX ix_forecast_model_versions_model_id ON forecast_model_versions (model_id);

CREATE INDEX ix_forecast_model_versions_org_id ON forecast_model_versions (org_id);

CREATE INDEX ix_forecast_model_versions_status ON forecast_model_versions (org_id, status);

CREATE TABLE forecast_tasks (
    task_no VARCHAR(64) NOT NULL, 
    store_id INTEGER, 
    sku_id INTEGER NOT NULL, 
    horizon_days INTEGER NOT NULL, 
    algorithm VARCHAR(60) NOT NULL, 
    selected_algorithm VARCHAR(60), 
    model_version_id INTEGER, 
    input_data_version VARCHAR(64), 
    feature_version VARCHAR(32), 
    parameters JSON, 
    profile JSON, 
    quality_report JSON, 
    metrics JSON, 
    selection_reason VARCHAR(600), 
    status VARCHAR(30) NOT NULL, 
    error_message TEXT, 
    duration_ms INTEGER, 
    async_task_id INTEGER, 
    history_days INTEGER, 
    started_at TIMESTAMP WITH TIME ZONE, 
    finished_at TIMESTAMP WITH TIME ZONE, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    CONSTRAINT pk_forecast_tasks PRIMARY KEY (id), 
    CONSTRAINT fk_forecast_tasks_model_version_id_forecast_model_versions FOREIGN KEY(model_version_id) REFERENCES forecast_model_versions (id), 
    CONSTRAINT fk_forecast_tasks_org_id_organizations FOREIGN KEY(org_id) REFERENCES organizations (id), 
    CONSTRAINT fk_forecast_tasks_sku_id_product_skus FOREIGN KEY(sku_id) REFERENCES product_skus (id), 
    CONSTRAINT fk_forecast_tasks_store_id_stores FOREIGN KEY(store_id) REFERENCES stores (id), 
    CONSTRAINT uq_forecast_task_no UNIQUE (org_id, task_no)
);

CREATE INDEX ix_forecast_tasks_task_no ON forecast_tasks (task_no);

CREATE INDEX ix_forecast_tasks_sku_id ON forecast_tasks (sku_id);

CREATE INDEX ix_forecast_tasks_store_id ON forecast_tasks (store_id);

CREATE INDEX ix_forecast_tasks_org_id ON forecast_tasks (org_id);

CREATE INDEX ix_forecast_tasks_org_status ON forecast_tasks (org_id, status);

CREATE TABLE forecast_backtest_runs (
    task_id INTEGER NOT NULL, 
    algorithm VARCHAR(60) NOT NULL, 
    family VARCHAR(30), 
    horizon_days INTEGER NOT NULL, 
    windows JSON, 
    metrics_per_window JSON, 
    aggregate_metrics JSON, 
    stability_score FLOAT, 
    cost_score FLOAT, 
    final_score FLOAT, 
    rank INTEGER, 
    duration_ms INTEGER, 
    status VARCHAR(30) NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    CONSTRAINT pk_forecast_backtest_runs PRIMARY KEY (id), 
    CONSTRAINT fk_forecast_backtest_runs_org_id_organizations FOREIGN KEY(org_id) REFERENCES organizations (id), 
    CONSTRAINT fk_forecast_backtest_runs_task_id_forecast_tasks FOREIGN KEY(task_id) REFERENCES forecast_tasks (id), 
    CONSTRAINT uq_backtest_task_algorithm UNIQUE (org_id, task_id, algorithm, horizon_days)
);

CREATE INDEX ix_forecast_backtest_runs_task_id ON forecast_backtest_runs (task_id);

CREATE TABLE forecast_features (
    task_id INTEGER NOT NULL, 
    feature_version VARCHAR(32) NOT NULL, 
    data_version VARCHAR(64), 
    schema_def JSON, 
    importance JSON, 
    exog_columns JSON, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    CONSTRAINT pk_forecast_features PRIMARY KEY (id), 
    CONSTRAINT fk_forecast_features_org_id_organizations FOREIGN KEY(org_id) REFERENCES organizations (id), 
    CONSTRAINT fk_forecast_features_task_id_forecast_tasks FOREIGN KEY(task_id) REFERENCES forecast_tasks (id), 
    CONSTRAINT uq_forecast_feature_task UNIQUE (org_id, task_id)
);

CREATE INDEX ix_forecast_features_task_id ON forecast_features (task_id);

ALTER TABLE forecast_results ADD COLUMN task_id INTEGER;

ALTER TABLE forecast_results ADD COLUMN store_id INTEGER;

ALTER TABLE forecast_results ADD COLUMN interval_level FLOAT;

ALTER TABLE forecast_results ADD COLUMN interval_coverage FLOAT;

ALTER TABLE forecast_results ADD COLUMN interval_method VARCHAR(40);

ALTER TABLE forecast_results ADD COLUMN actual_qty FLOAT;

ALTER TABLE forecast_results ADD COLUMN prediction_status VARCHAR(30) DEFAULT 'FORECAST' NOT NULL;

ALTER TABLE forecast_results ALTER COLUMN run_id DROP NOT NULL;

ALTER TABLE forecast_results ADD CONSTRAINT fk_forecast_results_task_id_forecast_tasks FOREIGN KEY(task_id) REFERENCES forecast_tasks (id);

ALTER TABLE forecast_results ADD CONSTRAINT fk_forecast_results_store_id_stores FOREIGN KEY(store_id) REFERENCES stores (id);

CREATE INDEX ix_forecast_results_task_id ON forecast_results (task_id);

CREATE INDEX ix_forecast_results_store_id ON forecast_results (store_id);

ALTER TABLE forecast_evaluations ADD COLUMN task_id INTEGER;

ALTER TABLE forecast_evaluations ADD COLUMN algorithm VARCHAR(60);

ALTER TABLE forecast_evaluations ADD COLUMN horizon_days INTEGER;

ALTER TABLE forecast_evaluations ADD COLUMN status VARCHAR(40) DEFAULT 'OK' NOT NULL;

ALTER TABLE forecast_evaluations ALTER COLUMN run_id DROP NOT NULL;

ALTER TABLE forecast_evaluations ADD CONSTRAINT fk_forecast_evaluations_task_id_forecast_tasks FOREIGN KEY(task_id) REFERENCES forecast_tasks (id);

CREATE INDEX ix_forecast_evaluations_task_id ON forecast_evaluations (task_id);

UPDATE alembic_version SET version_num='4f9f897fce3e' WHERE alembic_version.version_num = '9e5b7d80f654';

-- Running upgrade 4f9f897fce3e -> 33707272b1c9

CREATE TABLE replenishment_rules (
    name VARCHAR(200) NOT NULL, 
    is_default BOOLEAN NOT NULL, 
    service_level FLOAT NOT NULL, 
    review_period_days INTEGER NOT NULL, 
    budget_limit FLOAT, 
    allow_budget_override BOOLEAN NOT NULL, 
    constraints JSON, 
    version VARCHAR(32) NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_replenishment_rules_id ON replenishment_rules (id);

CREATE INDEX ix_replenishment_rules_org_id ON replenishment_rules (org_id);

CREATE TABLE replenishment_tasks (
    task_no VARCHAR(100) NOT NULL, 
    plan_type VARCHAR(20) NOT NULL, 
    status VARCHAR(30) NOT NULL, 
    rule_id INTEGER, 
    forecast_task_id INTEGER, 
    store_id INTEGER, 
    warehouse_id INTEGER, 
    demand_source VARCHAR(30), 
    idempotency_key VARCHAR(200), 
    submitted_by INTEGER, 
    approved_by INTEGER, 
    approved_at TIMESTAMP WITH TIME ZONE, 
    rejection_reason TEXT, 
    total_qty INTEGER NOT NULL, 
    total_amount FLOAT NOT NULL, 
    currency VARCHAR(10) NOT NULL, 
    budget_limit FLOAT, 
    budget_committed FLOAT, 
    risk_summary JSON, 
    warnings JSON, 
    dependency_snapshot JSON, 
    rules_version VARCHAR(32), 
    ai_note TEXT, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(forecast_task_id) REFERENCES forecast_tasks (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(rule_id) REFERENCES replenishment_rules (id), 
    FOREIGN KEY(store_id) REFERENCES stores (id), 
    FOREIGN KEY(warehouse_id) REFERENCES warehouses (id)
);

CREATE INDEX ix_replenishment_tasks_created_at ON replenishment_tasks (created_at);

CREATE INDEX ix_replenishment_tasks_id ON replenishment_tasks (id);

CREATE INDEX ix_replenishment_tasks_idempotency_key ON replenishment_tasks (idempotency_key);

CREATE INDEX ix_replenishment_tasks_org_id ON replenishment_tasks (org_id);

CREATE INDEX ix_replenishment_tasks_task_no ON replenishment_tasks (task_no);

CREATE TABLE replenishment_approvals (
    task_id INTEGER NOT NULL, 
    approver_id INTEGER NOT NULL, 
    decision VARCHAR(20) NOT NULL, 
    comment TEXT, 
    from_status VARCHAR(30), 
    to_status VARCHAR(30), 
    decided_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(task_id) REFERENCES replenishment_tasks (id)
);

CREATE INDEX ix_replenishment_approvals_id ON replenishment_approvals (id);

CREATE INDEX ix_replenishment_approvals_org_id ON replenishment_approvals (org_id);

CREATE INDEX ix_replenishment_approvals_task_id ON replenishment_approvals (task_id);

CREATE TABLE replenishment_items (
    task_id INTEGER NOT NULL, 
    sku_id INTEGER NOT NULL, 
    supplier_id INTEGER, 
    warehouse_id INTEGER, 
    on_hand INTEGER NOT NULL, 
    in_transit INTEGER NOT NULL, 
    committed INTEGER NOT NULL, 
    inventory_position FLOAT NOT NULL, 
    forecast_demand FLOAT NOT NULL, 
    safety_stock FLOAT NOT NULL, 
    reorder_point FLOAT NOT NULL, 
    target_stock FLOAT NOT NULL, 
    raw_quantity INTEGER NOT NULL, 
    suggested_qty INTEGER NOT NULL, 
    unit_cost FLOAT NOT NULL, 
    suggested_amount FLOAT NOT NULL, 
    currency VARCHAR(10) NOT NULL, 
    expected_stockout_date DATE, 
    expected_arrival_date DATE, 
    risk_level VARCHAR(20) NOT NULL, 
    suggestion_type VARCHAR(20) NOT NULL, 
    reason TEXT, 
    warnings JSON, 
    calculation JSON, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(sku_id) REFERENCES product_skus (id), 
    FOREIGN KEY(supplier_id) REFERENCES suppliers (id), 
    FOREIGN KEY(task_id) REFERENCES replenishment_tasks (id), 
    FOREIGN KEY(warehouse_id) REFERENCES warehouses (id)
);

CREATE INDEX ix_replenishment_items_id ON replenishment_items (id);

CREATE INDEX ix_replenishment_items_org_id ON replenishment_items (org_id);

CREATE INDEX ix_replenishment_items_sku_id ON replenishment_items (sku_id);

CREATE INDEX ix_replenishment_items_task_id ON replenishment_items (task_id);

CREATE TABLE replenishment_snapshots (
    task_id INTEGER NOT NULL, 
    stage VARCHAR(30) NOT NULL, 
    inputs JSON, 
    calculation JSON, 
    rules_version VARCHAR(32), 
    service_level FLOAT, 
    data_version JSON, 
    input_hash VARCHAR(64), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id), 
    FOREIGN KEY(task_id) REFERENCES replenishment_tasks (id)
);

CREATE INDEX ix_replenishment_snapshots_id ON replenishment_snapshots (id);

CREATE INDEX ix_replenishment_snapshots_org_id ON replenishment_snapshots (org_id);

CREATE INDEX ix_replenishment_snapshots_task_id ON replenishment_snapshots (task_id);

ALTER TABLE suppliers ADD COLUMN shelf_life_days INTEGER;

ALTER TABLE suppliers ADD COLUMN logistics_cost_per_unit FLOAT DEFAULT '0' NOT NULL;

UPDATE alembic_version SET version_num='33707272b1c9' WHERE alembic_version.version_num = '4f9f897fce3e';

-- Running upgrade 33707272b1c9 -> 7b1c9a24d6f1

CREATE TABLE knowledge_bases (
    name VARCHAR(200) NOT NULL, 
    code VARCHAR(100) NOT NULL, 
    description TEXT, 
    embedding_model VARCHAR(100) NOT NULL, 
    embedding_dim INTEGER NOT NULL, 
    chunk_size INTEGER NOT NULL, 
    chunk_overlap INTEGER NOT NULL, 
    is_default BOOLEAN NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    document_count INTEGER NOT NULL, 
    chunk_count INTEGER NOT NULL, 
    created_by INTEGER, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_knowledge_base_org_code UNIQUE (org_id, code), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_knowledge_bases_id ON knowledge_bases (id);

CREATE INDEX ix_knowledge_bases_org_id ON knowledge_bases (org_id);

CREATE INDEX ix_knowledge_bases_org_default ON knowledge_bases (org_id, is_default);

CREATE TABLE knowledge_documents (
    knowledge_base_id INTEGER NOT NULL, 
    title VARCHAR(500) NOT NULL, 
    doc_type VARCHAR(50) NOT NULL, 
    source VARCHAR(30) NOT NULL, 
    storage_object_id INTEGER, 
    filename VARCHAR(500), 
    content_type VARCHAR(200), 
    byte_size INTEGER NOT NULL, 
    content_hash VARCHAR(128), 
    parser VARCHAR(40), 
    text_length INTEGER NOT NULL, 
    chunk_count INTEGER NOT NULL, 
    status VARCHAR(30) NOT NULL, 
    error_message TEXT, 
    product_id INTEGER, 
    metadata_json JSON, 
    indexed_at TIMESTAMP WITH TIME ZONE, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(knowledge_base_id) REFERENCES knowledge_bases (id), 
    FOREIGN KEY(storage_object_id) REFERENCES storage_objects (id), 
    FOREIGN KEY(product_id) REFERENCES products (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_knowledge_documents_id ON knowledge_documents (id);

CREATE INDEX ix_knowledge_documents_org_id ON knowledge_documents (org_id);

CREATE INDEX ix_knowledge_documents_knowledge_base_id ON knowledge_documents (knowledge_base_id);

CREATE INDEX ix_knowledge_documents_status ON knowledge_documents (status);

CREATE INDEX ix_knowledge_documents_org_status ON knowledge_documents (org_id, status);

CREATE TABLE knowledge_chunks (
    knowledge_base_id INTEGER NOT NULL, 
    document_id INTEGER NOT NULL, 
    chunk_index INTEGER NOT NULL, 
    content TEXT NOT NULL, 
    char_start INTEGER NOT NULL, 
    char_end INTEGER NOT NULL, 
    token_estimate INTEGER NOT NULL, 
    vector_id VARCHAR(100), 
    embedding JSON, 
    metadata_json JSON, 
    is_active BOOLEAN NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_knowledge_chunk_doc_index UNIQUE (org_id, document_id, chunk_index), 
    FOREIGN KEY(knowledge_base_id) REFERENCES knowledge_bases (id), 
    FOREIGN KEY(document_id) REFERENCES knowledge_documents (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_knowledge_chunks_id ON knowledge_chunks (id);

CREATE INDEX ix_knowledge_chunks_org_id ON knowledge_chunks (org_id);

CREATE INDEX ix_knowledge_chunks_knowledge_base_id ON knowledge_chunks (knowledge_base_id);

CREATE INDEX ix_knowledge_chunks_document_id ON knowledge_chunks (document_id);

CREATE INDEX ix_knowledge_chunks_org_doc ON knowledge_chunks (org_id, document_id);

CREATE TABLE vector_embeddings (
    collection VARCHAR(100) NOT NULL, 
    item_id VARCHAR(100) NOT NULL, 
    text TEXT NOT NULL, 
    vector JSON NOT NULL, 
    metadata_json JSON, 
    dim INTEGER NOT NULL, 
    updated_ts TIMESTAMP WITH TIME ZONE NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_vector_embedding_item UNIQUE (org_id, collection, item_id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_vector_embeddings_id ON vector_embeddings (id);

CREATE INDEX ix_vector_embeddings_org_id ON vector_embeddings (org_id);

CREATE INDEX ix_vector_embeddings_collection ON vector_embeddings (collection);

CREATE TABLE agent_runs (
    run_no VARCHAR(64) NOT NULL, 
    agent_id VARCHAR(60) NOT NULL, 
    agent_name VARCHAR(200), 
    action VARCHAR(60), 
    status VARCHAR(30) NOT NULL, 
    graph_version VARCHAR(32) NOT NULL, 
    thread_id VARCHAR(64), 
    user_id INTEGER, 
    input_payload JSON, 
    output JSON, 
    error_code VARCHAR(60), 
    error_message TEXT, 
    nodes_executed JSON, 
    path_taken JSON, 
    requires_approval INTEGER NOT NULL, 
    approval_ref VARCHAR(120), 
    duration_ms INTEGER, 
    started_at TIMESTAMP WITH TIME ZONE, 
    finished_at TIMESTAMP WITH TIME ZONE, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_agent_runs_id ON agent_runs (id);

CREATE INDEX ix_agent_runs_org_id ON agent_runs (org_id);

CREATE INDEX ix_agent_runs_run_no ON agent_runs (run_no);

CREATE INDEX ix_agent_runs_agent_id ON agent_runs (agent_id);

CREATE INDEX ix_agent_runs_status ON agent_runs (status);

CREATE INDEX ix_agent_runs_thread_id ON agent_runs (thread_id);

CREATE INDEX ix_agent_runs_org_agent_status ON agent_runs (org_id, agent_id, status);

CREATE TABLE agent_messages (
    run_id INTEGER NOT NULL, 
    role VARCHAR(20) NOT NULL, 
    content TEXT NOT NULL, 
    node VARCHAR(120), 
    step INTEGER NOT NULL, 
    payload JSON, 
    token_estimate INTEGER NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(run_id) REFERENCES agent_runs (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_agent_messages_id ON agent_messages (id);

CREATE INDEX ix_agent_messages_org_id ON agent_messages (org_id);

CREATE INDEX ix_agent_messages_run_id ON agent_messages (run_id);

CREATE INDEX ix_agent_messages_run_step ON agent_messages (run_id, step);

CREATE TABLE skill_executions (
    run_id INTEGER NOT NULL, 
    skill_id VARCHAR(100) NOT NULL, 
    skill_name VARCHAR(200), 
    node_name VARCHAR(120), 
    step INTEGER NOT NULL, 
    status VARCHAR(30) NOT NULL, 
    params JSON, 
    result JSON, 
    result_summary VARCHAR(600), 
    error_message TEXT, 
    duration_ms FLOAT NOT NULL, 
    id SERIAL NOT NULL, 
    org_id INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    created_by INTEGER, 
    updated_by INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(run_id) REFERENCES agent_runs (id), 
    FOREIGN KEY(org_id) REFERENCES organizations (id)
);

CREATE INDEX ix_skill_executions_id ON skill_executions (id);

CREATE INDEX ix_skill_executions_org_id ON skill_executions (org_id);

CREATE INDEX ix_skill_executions_run_id ON skill_executions (run_id);

CREATE INDEX ix_skill_executions_skill_id ON skill_executions (skill_id);

CREATE INDEX ix_skill_executions_org_skill ON skill_executions (org_id, skill_id);

UPDATE alembic_version SET version_num='7b1c9a24d6f1' WHERE alembic_version.version_num = '33707272b1c9';

COMMIT;

