-- =====================================================
-- CONSULTAS DE VALIDACIÓN Y ANÁLISIS (PostgreSQL)
-- =====================================================

-- =====================================================
-- VALIDACIÓN DE CLAVES ÚNICAS (DUPLICADOS)
-- =====================================================

SELECT
    domain,
    COUNT(*) AS total
FROM company
GROUP BY domain
HAVING COUNT(*) > 1;

SELECT
    province_code,
    COUNT(*) AS total
FROM province
GROUP BY province_code
HAVING COUNT(*) > 1;

SELECT
    sector,
    COUNT(*) AS total
FROM sector
GROUP BY sector
HAVING COUNT(*) > 1;

SELECT
    mail_provider,
    COUNT(*) AS total
FROM mail_provider
GROUP BY mail_provider
HAVING COUNT(*) > 1;

SELECT
    competitor,
    COUNT(*) AS total
FROM competitor
GROUP BY competitor
HAVING COUNT(*) > 1;

SELECT
    segment,
    COUNT(*) AS total
FROM segment
GROUP BY segment
HAVING COUNT(*) > 1;

SELECT
    plan_name,
    COUNT(*) AS total
FROM plan
GROUP BY plan_name
HAVING COUNT(*) > 1;

-- =====================================================
-- VALIDACIÓN DE NULOS
-- =====================================================

SELECT *
FROM company
WHERE domain IS NULL;

SELECT *
FROM company
WHERE TRIM(domain) = '';

SELECT *
FROM company
WHERE name IS NULL;

SELECT *
FROM company
WHERE province_code IS NULL;

SELECT *
FROM company
WHERE sector IS NULL;

SELECT *
FROM company
WHERE employees IS NULL;

SELECT *
FROM company
WHERE has_security_team IS NULL;

SELECT *
FROM company
WHERE is_synthetic IS NULL;

SELECT *
FROM company
WHERE is_target IS NULL;

SELECT *
FROM evaluation
WHERE purchase_probability IS NULL;

SELECT *
FROM evaluation
WHERE recommended_plan IS NULL;

SELECT *
FROM evaluation
WHERE sales_tip IS NULL;

SELECT *
FROM reason
WHERE reason_text IS NULL;

SELECT *
FROM reason
WHERE TRIM(reason_text) = '';

-- =====================================================
-- VALIDACIÓN DE RANGOS
-- =====================================================

SELECT *
FROM company
WHERE employees < 0;

SELECT *
FROM evaluation
WHERE purchase_probability < 0
   OR purchase_probability > 1;

SELECT *
FROM evaluation
WHERE arr_potential_eur < 0;

SELECT *
FROM evaluation
WHERE expected_value_eur < 0;

-- =====================================================
-- VALIDACIÓN DE REFERENCIAS
-- =====================================================

SELECT
    c.domain
FROM company c
LEFT JOIN evaluation e
    ON c.domain = e.domain
WHERE e.domain IS NULL;

SELECT
    e.domain
FROM evaluation e
LEFT JOIN plan p
    ON e.recommended_plan = p.plan_name
WHERE e.recommended_plan IS NOT NULL
AND p.plan_name IS NULL;

SELECT
    c.domain
FROM company c
LEFT JOIN province p
    ON c.province_code = p.province_code
WHERE p.province_code IS NULL;

SELECT
    c.domain
FROM company c
LEFT JOIN sector s
    ON c.sector = s.sector
WHERE s.sector IS NULL;

SELECT
    c.domain
FROM company c
LEFT JOIN mail_provider mp
    ON c.mail_provider = mp.mail_provider
WHERE c.mail_provider IS NOT NULL
AND mp.mail_provider IS NULL;

SELECT
    c.domain
FROM company c
LEFT JOIN competitor cp
    ON c.competitor = cp.competitor
WHERE c.competitor IS NOT NULL
AND cp.competitor IS NULL;

SELECT
    c.domain
FROM company c
LEFT JOIN segment sg
    ON c.segment = sg.segment
WHERE c.segment IS NOT NULL
AND sg.segment IS NULL;

-- =====================================================
-- VALIDACIÓN DE REGLAS DE NEGOCIO
-- =====================================================

SELECT
    domain,
    purchase_probability
FROM evaluation
WHERE purchase_probability > 0.80
AND recommended_plan IS NULL;

SELECT
    domain,
    purchase_probability
FROM evaluation
WHERE purchase_probability = 1
AND sales_tip IS NULL;

SELECT
    domain,
    arr_potential_eur,
    expected_value_eur
FROM evaluation
WHERE expected_value_eur > arr_potential_eur;

SELECT
    c.domain,
    c.name
FROM company c
LEFT JOIN evaluation e
    ON c.domain = e.domain
WHERE e.domain IS NULL;

-- =====================================================
-- VALIDACIÓN DE CONSISTENCIA DEL MODELO
-- =====================================================

SELECT
    domain,
    COUNT(*) AS total_reasons
FROM reason
GROUP BY domain
ORDER BY total_reasons DESC;

SELECT
    domain,
    purchase_probability
FROM evaluation
WHERE purchase_probability NOT BETWEEN 0 AND 1;

SELECT
    domain,
    COUNT(*) AS total_reasons
FROM reason
GROUP BY domain
HAVING COUNT(*) < 2;

-- =====================================================
-- DISTRIBUCIÓN DATOS SINTÉTICOS
-- =====================================================

SELECT
    is_synthetic,
    COUNT(*) AS total
FROM company
GROUP BY is_synthetic;

-- =====================================================
-- DISTRIBUCIÓN POR SECTOR
-- =====================================================

SELECT
    sector,
    COUNT(*) AS total_companies
FROM company
GROUP BY sector
ORDER BY total_companies DESC;

-- =====================================================
-- DISTRIBUCIÓN POR SEGMENTO
-- =====================================================

SELECT
    segment,
    COUNT(*) AS total_companies
FROM company
GROUP BY segment
ORDER BY total_companies DESC;

-- =====================================================
-- DISTRIBUCIÓN POR PROVINCIA
-- =====================================================

SELECT
    province_code,
    COUNT(*) AS total_companies
FROM company
GROUP BY province_code
ORDER BY total_companies DESC;

-- =====================================================
-- DISTRIBUCIÓN POR PLAN RECOMENDADO
-- =====================================================

SELECT
    recommended_plan,
    COUNT(*) AS total_companies
FROM evaluation
GROUP BY recommended_plan
ORDER BY total_companies DESC;

-- =====================================================
-- TOP 50 OPORTUNIDADES COMERCIALES
-- =====================================================

SELECT
    c.name,
    c.domain,
    c.sector,
    c.segment,
    c.employees,
    c.is_target,
    e.purchase_probability,
    e.recommended_plan,
    e.arr_potential_eur,
    e.expected_value_eur,
    e.sales_tip
FROM company c
JOIN evaluation e
    ON c.domain = e.domain
ORDER BY e.purchase_probability DESC
LIMIT 50;

-- =====================================================
-- TOP 20 MAYOR ARR POTENCIAL
-- =====================================================

SELECT
    c.name,
    c.domain,
    e.arr_potential_eur,
    e.purchase_probability,
    e.recommended_plan
FROM company c
JOIN evaluation e
    ON c.domain = e.domain
ORDER BY e.arr_potential_eur DESC
LIMIT 20;

-- =====================================================
-- TOP 20 MAYOR EXPECTED VALUE
-- =====================================================

SELECT
    c.name,
    c.domain,
    e.expected_value_eur,
    e.purchase_probability,
    e.recommended_plan
FROM company c
JOIN evaluation e
    ON c.domain = e.domain
ORDER BY e.expected_value_eur DESC
LIMIT 20;

-- =====================================================
-- EMPRESAS SIN COMPETIDOR
-- =====================================================

SELECT
    domain,
    name,
    sector,
    employees
FROM company
WHERE competitor IS NULL;

-- =====================================================
-- EMPRESAS OBJETIVO
-- =====================================================

SELECT
    domain,
    name,
    sector,
    segment
FROM company
WHERE is_target = TRUE;

-- =====================================================
-- OPORTUNIDADES PRIORITARIAS SIN PLAN
-- =====================================================
-- Consulta informativa: estas evaluaciones se dejan
-- sin plan recomendado a propósito (campo en blanco).

SELECT
    domain,
    purchase_probability,
    COALESCE(recommended_plan, '') AS recommended_plan
FROM evaluation
WHERE purchase_probability >= 0.80
AND recommended_plan IS NULL
ORDER BY purchase_probability DESC;
