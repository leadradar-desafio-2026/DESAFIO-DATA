-- ============================================
-- DATABASE: CYBERSECURITY (PostgreSQL)
-- MODELO RELACIONAL EN 3FN
-- IDENTIFICADOR DE NEGOCIO: domain
-- ============================================
-- Se puede ejecutar varias veces: IF NOT EXISTS
-- no toca las tablas que ya existen.

-- ============================================
-- 1. LOOKUP TABLES
-- ============================================

CREATE TABLE IF NOT EXISTS province (
    province_code CHAR(2) PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS sector (
    sector VARCHAR(100) PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS mail_provider (
    mail_provider VARCHAR(100) PRIMARY KEY,
    is_microsoft BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS competitor (
    competitor VARCHAR(150) PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS segment (
    segment VARCHAR(100) PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS plan (
    plan_name VARCHAR(100) PRIMARY KEY
);

-- ============================================
-- 2. COMPANY
-- ============================================

CREATE TABLE IF NOT EXISTS company (

    domain VARCHAR(255) PRIMARY KEY,

    name VARCHAR(255) NOT NULL,

    province_code CHAR(2) NOT NULL,

    sector VARCHAR(100) NOT NULL,

    employees INTEGER NOT NULL
        CHECK (employees >= 0),

    has_security_team BOOLEAN NOT NULL,

    is_synthetic BOOLEAN NOT NULL DEFAULT FALSE,

    mail_provider VARCHAR(100),

    competitor VARCHAR(150),

    segment VARCHAR(100),

    is_target BOOLEAN NOT NULL,

    CONSTRAINT chk_company_domain_not_blank
        CHECK (TRIM(domain) <> ''),

    CONSTRAINT fk_company_province
        FOREIGN KEY (province_code)
        REFERENCES province(province_code),

    CONSTRAINT fk_company_sector
        FOREIGN KEY (sector)
        REFERENCES sector(sector),

    CONSTRAINT fk_company_mail_provider
        FOREIGN KEY (mail_provider)
        REFERENCES mail_provider(mail_provider),

    CONSTRAINT fk_company_competitor
        FOREIGN KEY (competitor)
        REFERENCES competitor(competitor),

    CONSTRAINT fk_company_segment
        FOREIGN KEY (segment)
        REFERENCES segment(segment)
);

-- ============================================
-- 3. EVALUATION
-- ============================================

CREATE TABLE IF NOT EXISTS evaluation (

    domain VARCHAR(255) PRIMARY KEY,

    purchase_probability NUMERIC(4,3)
        CHECK (
            purchase_probability >= 0
            AND purchase_probability <= 1
        ),

    recommended_plan VARCHAR(100),

    arr_potential_eur INTEGER
        CHECK (arr_potential_eur >= 0),

    expected_value_eur INTEGER
        CHECK (expected_value_eur >= 0),

    sales_tip VARCHAR(1000),

    CONSTRAINT fk_evaluation_company
        FOREIGN KEY (domain)
        REFERENCES company(domain),

    CONSTRAINT fk_evaluation_plan
        FOREIGN KEY (recommended_plan)
        REFERENCES plan(plan_name)
);

-- ============================================
-- 4. REASON
-- ============================================

CREATE TABLE IF NOT EXISTS reason (

    reason_id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    domain VARCHAR(255) NOT NULL,

    reason_text VARCHAR(500) NOT NULL,

    CONSTRAINT fk_reason_evaluation
        FOREIGN KEY (domain)
        REFERENCES evaluation(domain),

    CONSTRAINT uq_reason_domain_text
        UNIQUE (domain, reason_text)
);

-- ============================================
-- 5. ÍNDICES PARA LAS CONSULTAS DE LA API
-- ============================================

CREATE INDEX IF NOT EXISTS idx_company_sector
    ON company (sector);

CREATE INDEX IF NOT EXISTS idx_company_segment
    ON company (segment);

CREATE INDEX IF NOT EXISTS idx_company_province
    ON company (province_code);

CREATE INDEX IF NOT EXISTS idx_evaluation_probability
    ON evaluation (purchase_probability DESC);

CREATE INDEX IF NOT EXISTS idx_evaluation_plan
    ON evaluation (recommended_plan);
