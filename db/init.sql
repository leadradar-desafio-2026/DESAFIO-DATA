CREATE TABLE companies (
    domain               TEXT PRIMARY KEY CHECK (domain = lower(domain)),
    name                 TEXT NOT NULL,
    province_code        CHAR(2) NOT NULL CHECK (province_code ~ '^(0[1-9]|[1-4][0-9]|5[0-2])$'),
    sector               TEXT NOT NULL CHECK (sector IN ('industria','logistica','sanidad','retail',
                             'despacho_profesional','construccion','educacion','hosteleria',
                             'tecnologia','alimentacion')),
    employees            INTEGER NOT NULL CHECK (employees > 0),
    has_security_team    BOOLEAN,                       -- pendiente de confirmar por Data
    is_synthetic         BOOLEAN NOT NULL DEFAULT TRUE,
    mail_provider        TEXT NOT NULL CHECK (mail_provider IN ('m365','exchange_onprem','google','other')),
    competitor           TEXT CHECK (competitor IN ('mimecast','barracuda','trend_micro','sophos','other')),
    segment              TEXT NOT NULL CHECK (segment IN ('maduro','digital','legacy','competencia','fuera')),
    is_target            BOOLEAN GENERATED ALWAYS AS (mail_provider IN ('m365','exchange_onprem')) STORED,
    purchase_probability NUMERIC(3,2) NOT NULL CHECK (purchase_probability BETWEEN 0 AND 1),
    recommended_plan     TEXT CHECK (recommended_plan IN ('plan_1_business','plan_2_enterprise',
                             'plan_3_enterprise_backup','plan_4_compliance_awareness')),
    arr_potential_eur    INTEGER NOT NULL CHECK (arr_potential_eur >= 0),
    expected_value_eur   INTEGER NOT NULL CHECK (expected_value_eur >= 0),
    top_reasons          TEXT[] NOT NULL DEFAULT '{}',
    sales_tip            TEXT,

    -- Regla del contrato: si no usa Microsoft, sin plan y valor esperado 0
    CHECK (mail_provider IN ('m365','exchange_onprem')
           OR (recommended_plan IS NULL AND expected_value_eur = 0))
);