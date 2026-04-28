-- =========================================================================================
-- MASTER SCRIPT DE SETUP PARA NOVOS CLIENTES
-- Instruções: Selecione o banco de dados do cliente (USE banco_cliente;) e rode o script.
-- Uso: CALL spSetup_InicialCliente('2020-01-01', '2030-12-31');
-- =========================================================================================

DELIMITER $$

-- -----------------------------------------------------------------------------------------
-- 1. PROCEDURE AUXILIAR: INSERE NÃO INFORMADO
-- -----------------------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS `spAuxiliar_InsereNaoInformado` $$
CREATE DEFINER=`dm_matheus`@`%` PROCEDURE `spAuxiliar_InsereNaoInformado`(
    IN pNomeTabela VARCHAR(100),
    IN pNomeColunaId VARCHAR(100),
    IN pNomeColunaCodigo VARCHAR(100),
    IN pNomeColunaDescricao VARCHAR(100)
)
BEGIN
    SET @old_sql_mode = @@sql_mode;
    SET @@sql_mode = 'NO_AUTO_VALUE_ON_ZERO';

    SET @sql = CONCAT(
        'INSERT IGNORE INTO ', pNomeTabela, 
        ' (', pNomeColunaId, ', ', pNomeColunaCodigo, ', ', pNomeColunaDescricao, ')',
        ' VALUES (0, ''N/I'', ''(N/I) - Não Informado'');'
    );

    PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

    SET @sql_alter = CONCAT('ALTER TABLE ', pNomeTabela, ' AUTO_INCREMENT = 1;');
    PREPARE stmt_alter FROM @sql_alter; EXECUTE stmt_alter; DEALLOCATE PREPARE stmt_alter;

    SET @@sql_mode = @old_sql_mode;
END $$


-- -----------------------------------------------------------------------------------------
-- 2. PROCEDURE: SETUP DO CALENDÁRIO (DIM TEMPO)
-- -----------------------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS `spSetup_DimTempo` $$
CREATE DEFINER=`dm_matheus`@`%` PROCEDURE `spSetup_DimTempo`(IN pDataInicio DATE, IN pDataFim DATE)
BEGIN
    DECLARE vDataCorrente DATE;
    
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    SET vDataCorrente = pDataInicio;

    DROP TABLE IF EXISTS tbDimTempo;

    CREATE TABLE `tbDimTempo` (
      `IdTempo` INT NOT NULL, `DataCompleta` DATE NOT NULL, `Ano` SMALLINT NOT NULL,
      `TrimestreAno` TINYINT NOT NULL, `NomeTrimestre` VARCHAR(15) NOT NULL, `AnoTrimestre` VARCHAR(8) NOT NULL,
      `MesAno` TINYINT NOT NULL, `NomeMes` VARCHAR(20) NOT NULL, `NomeMesAbrev` CHAR(3) NOT NULL,
      `AnoMes` VARCHAR(7) NOT NULL, `SemanaAno` TINYINT NOT NULL, `AnoSemana` VARCHAR(8) NOT NULL,
      `DiaMes` TINYINT NOT NULL, `DiaAno` SMALLINT NOT NULL, `DiaSemana` TINYINT NOT NULL,
      `NomeDiaSemana` VARCHAR(20) NOT NULL, `NomeDiaSemanaAbrev` CHAR(3) NOT NULL,
      `FlagFinalDeSemana` BOOLEAN NOT NULL, `FlagDiaUtil` BOOLEAN NOT NULL,
      `FlagFeriado` BOOLEAN NOT NULL DEFAULT FALSE, `FlagInicioDeMes` BOOLEAN NOT NULL,
      `FlagFimDeMes` BOOLEAN NOT NULL, `NomeEvento` VARCHAR(100) NULL, `TipoEvento` VARCHAR(50) NULL,
      PRIMARY KEY (`IdTempo`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

    START TRANSACTION;

        INSERT INTO tbDimTempo (
            IdTempo, DataCompleta, Ano, TrimestreAno, NomeTrimestre, AnoTrimestre, MesAno, NomeMes, NomeMesAbrev, AnoMes,
            SemanaAno, AnoSemana, DiaMes, DiaAno, DiaSemana, NomeDiaSemana, NomeDiaSemanaAbrev,
            FlagFinalDeSemana, FlagDiaUtil, FlagFeriado, FlagInicioDeMes, FlagFimDeMes
        ) VALUES (
            0, "1900-01-01", 0, 0, 'N/I', 'N/I', 0, 'N/I', 'N/I', 'N/I', 0, 'N/I', 0, 0, 0, 'N/I', 'N/I',
            FALSE, FALSE, FALSE, FALSE, FALSE
        );

        WHILE vDataCorrente <= pDataFim DO
            INSERT INTO tbDimTempo (
                IdTempo, DataCompleta, Ano, TrimestreAno, NomeTrimestre, AnoTrimestre, MesAno, NomeMes, NomeMesAbrev, AnoMes,
                SemanaAno, AnoSemana, DiaMes, DiaAno, DiaSemana, NomeDiaSemana, NomeDiaSemanaAbrev,
                FlagFinalDeSemana, FlagDiaUtil, FlagFeriado, FlagInicioDeMes, FlagFimDeMes
            ) VALUES (
                YEAR(vDataCorrente) * 10000 + MONTH(vDataCorrente) * 100 + DAY(vDataCorrente), vDataCorrente, YEAR(vDataCorrente),
                QUARTER(vDataCorrente), CONCAT(QUARTER(vDataCorrente), 'º Trimestre'), CONCAT(YEAR(vDataCorrente), '/T', QUARTER(vDataCorrente)),
                MONTH(vDataCorrente),
                CASE MONTH(vDataCorrente)
                    WHEN 1 THEN 'Janeiro' WHEN 2 THEN 'Fevereiro' WHEN 3 THEN 'Março' WHEN 4 THEN 'Abril' WHEN 5 THEN 'Maio' WHEN 6 THEN 'Junho'
                    WHEN 7 THEN 'Julho' WHEN 8 THEN 'Agosto' WHEN 9 THEN 'Setembro' WHEN 10 THEN 'Outubro' WHEN 11 THEN 'Novembro' WHEN 12 THEN 'Dezembro'
                END,
                CASE MONTH(vDataCorrente)
                    WHEN 1 THEN 'Jan' WHEN 2 THEN 'Fev' WHEN 3 THEN 'Mar' WHEN 4 THEN 'Abr' WHEN 5 THEN 'Mai' WHEN 6 THEN 'Jun'
                    WHEN 7 THEN 'Jul' WHEN 8 THEN 'Ago' WHEN 9 THEN 'Set' WHEN 10 THEN 'Out' WHEN 11 THEN 'Nov' WHEN 12 THEN 'Dez'
                END,
                DATE_FORMAT(vDataCorrente, '%Y-%m'), WEEKOFYEAR(vDataCorrente), CONCAT(YEAR(vDataCorrente), '-S', LPAD(WEEKOFYEAR(vDataCorrente), 2, '0')),
                DAYOFMONTH(vDataCorrente), DAYOFYEAR(vDataCorrente), DAYOFWEEK(vDataCorrente),
                CASE DAYOFWEEK(vDataCorrente)
                    WHEN 1 THEN 'Domingo' WHEN 2 THEN 'Segunda-feira' WHEN 3 THEN 'Terça-feira' WHEN 4 THEN 'Quarta-feira' WHEN 5 THEN 'Quinta-feira' WHEN 6 THEN 'Sexta-feira' WHEN 7 THEN 'Sábado'
                END,
                CASE DAYOFWEEK(vDataCorrente)
                    WHEN 1 THEN 'Dom' WHEN 2 THEN 'Seg' WHEN 3 THEN 'Ter' WHEN 4 THEN 'Qua' WHEN 5 THEN 'Qui' WHEN 6 THEN 'Sex' WHEN 7 THEN 'Sáb'
                END,
                IF(DAYOFWEEK(vDataCorrente) IN (1, 7), TRUE, FALSE), IF(DAYOFWEEK(vDataCorrente) IN (1, 7), FALSE, TRUE),
                FALSE, IF(DAYOFMONTH(vDataCorrente) = 1, TRUE, FALSE), IF(LAST_DAY(vDataCorrente) = vDataCorrente, TRUE, FALSE)
            );
            SET vDataCorrente = DATE_ADD(vDataCorrente, INTERVAL 1 DAY);
        END WHILE;
    COMMIT;
END $$

-- -----------------------------------------------------------------------------------------
-- 3. PROCEDURE MESTRA DE INICIALIZAÇÃO (O SETUP FÍSICO)
-- -----------------------------------------------------------------------------------------
-- Você vai rodar esta procedure UMA ÚNICA VEZ para cada cliente novo!
DROP PROCEDURE IF EXISTS `spSetup_InicialCliente` $$
CREATE DEFINER=`dm_matheus`@`%` PROCEDURE `spSetup_InicialCliente`(IN pDataInicioCalendario DATE, IN pDataFimCalendario DATE)
BEGIN

    -- Passo 1: Criar a tabela de Layout da DRE
    CREATE TABLE IF NOT EXISTS tbDimLayoutDRE (
        Ordem INT PRIMARY KEY,
        Grupo VARCHAR(50),
        LinhaDRE VARCHAR(100),
        Tipo CHAR(2)
    );

    -- Passo 2: Limpar e Popular a DRE (INSERT IGNORE evita duplicar se rodar duas vezes)
    TRUNCATE TABLE tbDimLayoutDRE;
    INSERT INTO tbDimLayoutDRE (ordem, grupo, linha_dre, tipo) VALUES
    (1, '1. Receitas', '(=) RECEITA OPERACIONAL BRUTA', 'ST'),
    (2, '1. Receitas', 'Receita Operacional', 'A'),
    (4, '1. Receitas', 'Deduções da Receita', 'A'),
    (5, '1. Receitas', '(=) RECEITA OPERACIONAL LÍQUIDA', 'ST'),
    (6, '2. Despesas', 'Custo Variável', 'A'),
    (7, '2. Despesas', '(=) MARGEM DE CONTRIBUIÇÃO', 'ST'),
    (8, '2. Despesas', 'Custo Fixo', 'A'),
    (9, '2. Despesas', '(=) LUCRO OPERACIONAL', 'ST'),
    (10, '2. Despesas', 'Receita Não Operacional', 'A'),
    (11, '2. Despesas', 'Despesa Não Operacional', 'A'),
    (12, '2. Despesas', 'Investimentos', 'A'),
    (13, '2. Despesas', '(=) LUCRO LÍQUIDO', 'ST'),
    (14, '3. Indicadores', 'CMV', 'ST'),
    (15, '3. Indicadores', 'Margem de Contribuição', 'ST'),
    (16, '3. Indicadores', '% MC', 'ST'),
    (17, '3. Indicadores', '% ML', 'ST');

    -- Passo 3: Criar e popular a DimTempo
    CALL spSetup_DimTempo(pDataInicioCalendario, pDataFimCalendario);

    SELECT 'Setup do novo cliente concluído com sucesso!';

END $$

DELIMITER ;