# Buscar os dados do BrasilAPI

-- 1. Cria a tabela com a coluna do Dia da Semana
CREATE TABLE IF NOT EXISTS DATAMAT_DW.tbAuxFeriados (
    DataFeriado DATE PRIMARY KEY,
    NomeFeriado VARCHAR(100),
    DiaSemana VARCHAR(20), 
    FlagFacultativo BOOLEAN NOT NULL DEFAULT FALSE
);

-- 2. Limpa a tabela para evitar duplicados
TRUNCATE TABLE DATAMAT_DW.tbAuxFeriados;

-- 3. Insere todos os Feriados Fixos, Móveis e Facultativos (2025 a 2030)
INSERT IGNORE INTO DATAMAT_DW.tbAuxFeriados (DataFeriado, NomeFeriado, DiaSemana, FlagFacultativo) VALUES 

-- ================= FERIADOS 2025 =================
('2025-01-01', 'Confraternização Mundial', 'quarta-feira', FALSE),
('2025-03-03', 'Carnaval', 'segunda-feira', TRUE), -- Emenda
('2025-03-04', 'Carnaval', 'terça-feira', TRUE),
('2025-04-18', 'Sexta-feira Santa', 'sexta-feira', FALSE),
('2025-04-20', 'Páscoa', 'domingo', FALSE),
('2025-04-21', 'Tiradentes', 'segunda-feira', FALSE),
('2025-05-01', 'Dia do Trabalho', 'quinta-feira', FALSE),
('2025-06-19', 'Corpus Christi', 'quinta-feira', TRUE),
('2025-09-07', 'Independência do Brasil', 'domingo', FALSE),
('2025-10-12', 'Nossa Senhora Aparecida', 'domingo', FALSE),
('2025-11-02', 'Finados', 'domingo', FALSE),
('2025-11-15', 'Proclamação da República', 'sábado', FALSE),
('2025-11-20', 'Dia da Consciência Negra', 'quinta-feira', FALSE),
('2025-12-25', 'Natal', 'quinta-feira', FALSE),

-- ================= FERIADOS 2026 =================
('2026-01-01', 'Confraternização Mundial', 'quinta-feira', FALSE),
('2026-02-16', 'Carnaval', 'segunda-feira', TRUE), -- Emenda
('2026-02-17', 'Carnaval', 'terça-feira', TRUE),
('2026-04-03', 'Sexta-feira Santa', 'sexta-feira', FALSE),
('2026-04-05', 'Páscoa', 'domingo', FALSE),
('2026-04-21', 'Tiradentes', 'terça-feira', FALSE),
('2026-05-01', 'Dia do Trabalho', 'sexta-feira', FALSE),
('2026-06-04', 'Corpus Christi', 'quinta-feira', TRUE),
('2026-09-07', 'Independência do Brasil', 'segunda-feira', FALSE),
('2026-10-12', 'Nossa Senhora Aparecida', 'segunda-feira', FALSE),
('2026-11-02', 'Finados', 'segunda-feira', FALSE),
('2026-11-15', 'Proclamação da República', 'domingo', FALSE),
('2026-11-20', 'Dia da Consciência Negra', 'sexta-feira', FALSE),
('2026-12-25', 'Natal', 'sexta-feira', FALSE),

-- ================= FERIADOS 2027 =================
('2027-01-01', 'Confraternização Mundial', 'sexta-feira', FALSE),
('2027-02-08', 'Carnaval', 'segunda-feira', TRUE), -- Emenda
('2027-02-09', 'Carnaval', 'terça-feira', TRUE),
('2027-03-26', 'Sexta-feira Santa', 'sexta-feira', FALSE),
('2027-03-28', 'Páscoa', 'domingo', FALSE),
('2027-04-21', 'Tiradentes', 'quarta-feira', FALSE),
('2027-05-01', 'Dia do Trabalho', 'sábado', FALSE),
('2027-05-27', 'Corpus Christi', 'quinta-feira', TRUE),
('2027-09-07', 'Independência do Brasil', 'terça-feira', FALSE),
('2027-10-12', 'Nossa Senhora Aparecida', 'terça-feira', FALSE),
('2027-11-02', 'Finados', 'terça-feira', FALSE),
('2027-11-15', 'Proclamação da República', 'segunda-feira', FALSE),
('2027-11-20', 'Dia da Consciência Negra', 'sábado', FALSE),
('2027-12-25', 'Natal', 'sábado', FALSE),

-- ================= FERIADOS 2028 =================
('2028-01-01', 'Confraternização Mundial', 'sábado', FALSE),
('2028-02-28', 'Carnaval', 'segunda-feira', TRUE), -- Emenda
('2028-02-29', 'Carnaval', 'terça-feira', TRUE),
('2028-04-14', 'Sexta-feira Santa', 'sexta-feira', FALSE),
('2028-04-16', 'Páscoa', 'domingo', FALSE),
('2028-04-21', 'Tiradentes', 'sexta-feira', FALSE),
('2028-05-01', 'Dia do Trabalho', 'segunda-feira', FALSE),
('2028-06-15', 'Corpus Christi', 'quinta-feira', TRUE),
('2028-09-07', 'Independência do Brasil', 'quinta-feira', FALSE),
('2028-10-12', 'Nossa Senhora Aparecida', 'quinta-feira', FALSE),
('2028-11-02', 'Finados', 'quinta-feira', FALSE),
('2028-11-15', 'Proclamação da República', 'quarta-feira', FALSE),
('2028-11-20', 'Dia da Consciência Negra', 'segunda-feira', FALSE),
('2028-12-25', 'Natal', 'segunda-feira', FALSE),

-- ================= FERIADOS 2029 =================
('2029-01-01', 'Confraternização Mundial', 'segunda-feira', FALSE),
('2029-02-12', 'Carnaval', 'segunda-feira', TRUE), -- Emenda
('2029-02-13', 'Carnaval', 'terça-feira', TRUE),
('2029-03-30', 'Sexta-feira Santa', 'sexta-feira', FALSE),
('2029-04-01', 'Páscoa', 'domingo', FALSE),
('2029-04-21', 'Tiradentes', 'sábado', FALSE),
('2029-05-01', 'Dia do Trabalho', 'terça-feira', FALSE),
('2029-05-31', 'Corpus Christi', 'quinta-feira', TRUE),
('2029-09-07', 'Independência do Brasil', 'sexta-feira', FALSE),
('2029-10-12', 'Nossa Senhora Aparecida', 'sexta-feira', FALSE),
('2029-11-02', 'Finados', 'sexta-feira', FALSE),
('2029-11-15', 'Proclamação da República', 'quinta-feira', FALSE),
('2029-11-20', 'Dia da Consciência Negra', 'terça-feira', FALSE),
('2029-12-25', 'Natal', 'terça-feira', FALSE),

-- ================= FERIADOS 2030 =================
('2030-01-01', 'Confraternização Mundial', 'terça-feira', FALSE),
('2030-03-04', 'Carnaval', 'segunda-feira', TRUE), -- Emenda
('2030-03-05', 'Carnaval', 'terça-feira', TRUE),
('2030-04-19', 'Sexta-feira Santa', 'sexta-feira', FALSE),
('2030-04-21', 'Páscoa / Tiradentes', 'domingo', FALSE), -- Colisão de datas no domingo
('2030-05-01', 'Dia do Trabalho', 'quarta-feira', FALSE),
('2030-06-20', 'Corpus Christi', 'quinta-feira', TRUE),
('2030-09-07', 'Independência do Brasil', 'sábado', FALSE),
('2030-10-12', 'Nossa Senhora Aparecida', 'sábado', FALSE),
('2030-11-02', 'Finados', 'sábado', FALSE),
('2030-11-15', 'Proclamação da República', 'sexta-feira', FALSE),
('2030-11-20', 'Dia da Consciência Negra', 'quarta-feira', FALSE),
('2030-12-25', 'Natal', 'quarta-feira', FALSE);