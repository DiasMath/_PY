CREATE DEFINER=`dm_matheus`@`%` PROCEDURE `spSetup_DimTempo`(
/* =========================================================================================================
-- PROCEDURE: spSetup_DimTempo
-- DATA DE ATUALIZAÇÃO: 08/06/2026
-- 
-- PROPÓSITO:
--   Cria e popula a tabela de Dimensão Tempo (tbDimTempo) de forma centralizada e otimizada.
--   Esta procedure utiliza uma arquitetura "Multi-Tenant", gerando os dados numa 
--   tabela temporária em memória e injetando-os dinamicamente no banco de dados do cliente desejado.
--
-- ARQUITETURA MULTI-HIERARQUIA:
--   A tabela gerada contém duas hierarquias de tempo a conviver pacificamente:
--   1. Calendário Padrão/Financeiro: Baseado no mês civil Gregoriano.
--   2. Calendário Comercial/Varejo: Baseado em semanas completas que iniciam à Segunda-feira. 
--      (Dias que quebram o mês no fim de semana são atribuídos ao mês da sua respectiva Segunda-feira).
--
-- PARÂMETROS:
--   @pNomeBanco   (VARCHAR) -> Nome do Schema/Database de destino do cliente (Ex: 'LOJA_DW')
--   @pDataInicio  (DATE)    -> Data inicial de geração do calendário (Ex: '2020-01-01')
--   @pDataFim     (DATE)    -> Data final de geração do calendário (Ex: '2030-12-31')
--
-- WORKFLOW:
--   1. DROP & CREATE TEMP: Cria a estrutura na memória (`temp_DimTempo`).
--   2. REGISTO ZERO: Insere o ID 0 ('1900-01-01') para garantir integridade referencial de datas nulas.
--   3. MOTOR DE GERAÇÃO: Um laço `WHILE` gera dia a dia, calculando os atributos do calendário Padrão e Comercial.
--   4. CURADORIA CROSS-DB: Cruza com a `DATAMAT_DW.tbAuxFeriados` para identificar feriados e ajustar a FlagDiaUtil.
--   5. DEPLOY DINÂMICO: Usa Prepared Statements (SQL Dinâmico) para recriar a tabela no banco destino 
--      e fazer um "Insert Select" massivo, garantindo execução em frações de segundo.
--
-- DEPENDÊNCIAS:
--   - Banco Central: DATAMAT_DW
--   - Tabela Externa: DATAMAT_DW.tbAuxFeriados (Obrigatória para mapeamento de Feriados/Facultativos)
--
-- =========================================================================================================
-- COMO EXECUTAR (EXEMPLO PRÁTICO):
-- =========================================================================================================
-- Você deve chamar (CALL) esta Procedure passando os 3 parâmetros estipulados. 
-- Idealmente, isto deve ser colocado num Job diário (Event/Scheduler do MySQL ou via ferramenta de ETL 
-- como Pentaho/Data Factory) após a atualização da tabela de feriados.
--
-- Exemplo de Execução Manual no Console SQL:
--   CALL DATAMAT_DW.spSetup_DimTempo('LOJA_DW', '2020-01-01', '2035-12-31');
--
-- Onde:
--   - 'LOJA_DW'    -> É o banco de dados/schema onde a tabela final tbDimTempo será criada.
--   - '2020-01-01' -> É a data onde o seu calendário começa.
--   - '2035-12-31' -> É o horizonte final do seu calendário.
-- ========================================================================================================= */

    IN pNomeBanco VARCHAR(100), -- Nome do Banco Destino
    IN pDataInicio DATE, -- Data Inicio
    IN pDataFim DATE -- Data Fim
)
    COMMENT 'Setup Centralizado DimTempo (Padrão ISO, Comercial, Cross-DB)'
BEGIN
    -- ====================================================================
    -- ETAPA 1: DECLARAÇÕES E CONTROLE DE ERROS
    -- ====================================================================
    DECLARE v_old_sql_safe_updates INT;
    DECLARE vDataCorrente DATE;
    DECLARE vDataSegunda DATE; 
    DECLARE vHoje DATE; 
    
    -- Handler de erro para garantir o ROLLBACK em caso de falha.
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        SET @@SESSION.sql_safe_updates = v_old_sql_safe_updates;
        ROLLBACK;
        RESIGNAL;
    END;

    SET v_old_sql_safe_updates = @@SESSION.sql_safe_updates;
    SET @@SESSION.sql_safe_updates = 0;
    
    SET vDataCorrente = pDataInicio;
    SET vHoje = CURRENT_DATE(); 

    SELECT CONCAT('Iniciando a geração da tbDimTempo para o banco: ', pNomeBanco) AS 'Status';

    -- ====================================================================
    -- ETAPA 2: CRIAÇÃO DA TABELA TEMPORÁRIA (Em Memória / Rápida)
    -- ====================================================================
    DROP TEMPORARY TABLE IF EXISTS temp_DimTempo;

    CREATE TEMPORARY TABLE temp_DimTempo (
      `IdTempo` INT NOT NULL,
      `DataCompleta` DATE NOT NULL,
      `Ano` SMALLINT NOT NULL,
      `TrimestreAno` TINYINT NOT NULL,
      `NomeTrimestre` VARCHAR(15) NOT NULL,
      `AnoTrimestre` VARCHAR(8) NOT NULL,
      `MesAno` TINYINT NOT NULL,
      `NomeMes` VARCHAR(20) NOT NULL,
      `NomeMesAbrev` CHAR(3) NOT NULL,
      `AnoMes` VARCHAR(7) NOT NULL,
      `SemanaAno` TINYINT NOT NULL,
      `SemanaMes` TINYINT NOT NULL,
      `AnoSemana` VARCHAR(8) NOT NULL,
      `DiaMes` TINYINT NOT NULL,
      `DiaAno` SMALLINT NOT NULL,
      `DiaSemana` TINYINT NOT NULL,
      `NomeDiaSemana` VARCHAR(20) NOT NULL,
      `NomeDiaSemanaCurto` VARCHAR(15) NOT NULL,
      `NomeDiaSemanaAbrev` CHAR(3) NOT NULL,
      
      -- Campos Comerciais
      `AnoComercial` SMALLINT NOT NULL,
      `TrimestreAnoComercial` TINYINT NOT NULL,
      `NomeTrimestreComercial` VARCHAR(15) NOT NULL,
      `AnoTrimestreComercial` VARCHAR(8) NOT NULL,
      `MesAnoComercial` TINYINT NOT NULL,
      `NomeMesComercial` VARCHAR(20) NOT NULL,
      `NomeMesAbrevComercial` CHAR(3) NOT NULL,
      `AnoMesComercial` VARCHAR(7) NOT NULL,
      `SemanaAnoComercial` TINYINT NOT NULL,
      `SemanaMesComercial` TINYINT NOT NULL,
      `AnoSemanaComercial` VARCHAR(8) NOT NULL,
      `DiaMesComercial` TINYINT NOT NULL,
      
      `DiaUtilSequencial` TINYINT NULL,

      `OffsetAno` INT NOT NULL,
      `OffsetMes` INT NOT NULL,
      `OffsetSemana` INT NOT NULL,

      `FlagFinalDeSemana` BOOLEAN NOT NULL,
      `FlagDiaUtil` BOOLEAN NOT NULL,
      `FlagFeriado` BOOLEAN NOT NULL DEFAULT FALSE,
      `FlagFacultativo` BOOLEAN NOT NULL DEFAULT FALSE,
      `FlagInicioDeMes` BOOLEAN NOT NULL,
      `FlagFimDeMes` BOOLEAN NOT NULL,
      `NomeEvento` VARCHAR(100) NULL,
      `TipoEvento` VARCHAR(50) NULL,
      PRIMARY KEY (`IdTempo`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

    -- ====================================================================
    -- ETAPA 3: POPULAR A TEMPORÁRIA
    -- ====================================================================
    START TRANSACTION;

        -- Inserir o Membro "Data Não Informada" (ID=0)
        INSERT INTO temp_DimTempo (
            IdTempo, DataCompleta, Ano, TrimestreAno, NomeTrimestre, AnoTrimestre, MesAno, NomeMes, NomeMesAbrev, AnoMes,
            SemanaAno, SemanaMes, AnoSemana, DiaMes, DiaAno, DiaSemana, NomeDiaSemana, NomeDiaSemanaCurto, NomeDiaSemanaAbrev,
            AnoComercial, TrimestreAnoComercial, NomeTrimestreComercial, AnoTrimestreComercial, MesAnoComercial, 
            NomeMesComercial, NomeMesAbrevComercial, AnoMesComercial, SemanaAnoComercial, SemanaMesComercial, AnoSemanaComercial,
            DiaMesComercial, DiaUtilSequencial,
            OffsetAno, OffsetMes, OffsetSemana,
            FlagFinalDeSemana, FlagDiaUtil, FlagFeriado, FlagFacultativo, FlagInicioDeMes, FlagFimDeMes
        ) VALUES (
            0, "1900-01-01", 0, 0, 'N/I', 'N/I', 0, 'N/I', 'N/I', 'N/I', 0, 0, 'N/I', 0, 0, 0, 'N/I', 'N/I', 'N/I',
            0, 0, 'N/I', 'N/I', 0, 'N/I', 'N/I', 'N/I', 0, 0, 'N/I',
            0, NULL,
            -9999, -9999, -9999,
            FALSE, FALSE, FALSE, FALSE, FALSE, FALSE
        );

        -- Loop para popular dia a dia
        WHILE vDataCorrente <= pDataFim DO
            
            SET vDataSegunda = DATE_ADD(vDataCorrente, INTERVAL -WEEKDAY(vDataCorrente) DAY);

            INSERT INTO temp_DimTempo (
                IdTempo, DataCompleta, Ano, TrimestreAno, NomeTrimestre, AnoTrimestre, MesAno, NomeMes, NomeMesAbrev, AnoMes,
                SemanaAno, SemanaMes, AnoSemana, DiaMes, DiaAno, DiaSemana, NomeDiaSemana, NomeDiaSemanaCurto, NomeDiaSemanaAbrev,
                AnoComercial, TrimestreAnoComercial, NomeTrimestreComercial, AnoTrimestreComercial, MesAnoComercial, 
                NomeMesComercial, NomeMesAbrevComercial, AnoMesComercial, SemanaAnoComercial, SemanaMesComercial, AnoSemanaComercial,
                DiaMesComercial, DiaUtilSequencial,
                OffsetAno, OffsetMes, OffsetSemana,
                FlagFinalDeSemana, FlagDiaUtil, FlagFeriado, FlagFacultativo, FlagInicioDeMes, FlagFimDeMes
            ) VALUES (
                YEAR(vDataCorrente) * 10000 + MONTH(vDataCorrente) * 100 + DAY(vDataCorrente),
                vDataCorrente, YEAR(vDataCorrente), QUARTER(vDataCorrente), CONCAT(QUARTER(vDataCorrente), 'º Trimestre'),
                CONCAT(YEAR(vDataCorrente), '/T', QUARTER(vDataCorrente)), MONTH(vDataCorrente),
                CASE MONTH(vDataCorrente) WHEN 1 THEN 'Janeiro' WHEN 2 THEN 'Fevereiro' WHEN 3 THEN 'Março' WHEN 4 THEN 'Abril' WHEN 5 THEN 'Maio' WHEN 6 THEN 'Junho' WHEN 7 THEN 'Julho' WHEN 8 THEN 'Agosto' WHEN 9 THEN 'Setembro' WHEN 10 THEN 'Outubro' WHEN 11 THEN 'Novembro' WHEN 12 THEN 'Dezembro' END,
                CASE MONTH(vDataCorrente) WHEN 1 THEN 'Jan' WHEN 2 THEN 'Fev' WHEN 3 THEN 'Mar' WHEN 4 THEN 'Abr' WHEN 5 THEN 'Mai' WHEN 6 THEN 'Jun' WHEN 7 THEN 'Jul' WHEN 8 THEN 'Ago' WHEN 9 THEN 'Set' WHEN 10 THEN 'Out' WHEN 11 THEN 'Nov' WHEN 12 THEN 'Dez' END,
                DATE_FORMAT(vDataCorrente, '%Y-%m'), WEEKOFYEAR(vDataCorrente),
                ((DAYOFMONTH(vDataCorrente) - 1 + WEEKDAY(DATE_FORMAT(vDataCorrente, '%Y-%m-01'))) DIV 7) + 1,
                CONCAT(LEFT(YEARWEEK(vDataCorrente, 3), 4), '-S', RIGHT(YEARWEEK(vDataCorrente, 3), 2)), DAYOFMONTH(vDataCorrente), DAYOFYEAR(vDataCorrente),
                WEEKDAY(vDataCorrente) + 1,
                CASE WEEKDAY(vDataCorrente) + 1 WHEN 1 THEN 'Segunda-feira' WHEN 2 THEN 'Terça-feira' WHEN 3 THEN 'Quarta-feira' WHEN 4 THEN 'Quinta-feira' WHEN 5 THEN 'Sexta-feira' WHEN 6 THEN 'Sábado' WHEN 7 THEN 'Domingo' END,
                CASE WEEKDAY(vDataCorrente) + 1 WHEN 1 THEN 'Segunda' WHEN 2 THEN 'Terça' WHEN 3 THEN 'Quarta' WHEN 4 THEN 'Quinta' WHEN 5 THEN 'Sexta' WHEN 6 THEN 'Sábado' WHEN 7 THEN 'Domingo' END,
                CASE WEEKDAY(vDataCorrente) + 1 WHEN 1 THEN 'Seg' WHEN 2 THEN 'Ter' WHEN 3 THEN 'Qua' WHEN 4 THEN 'Qui' WHEN 5 THEN 'Sex' WHEN 6 THEN 'Sáb' WHEN 7 THEN 'Dom' END,
                
                -- Comercial
                YEAR(vDataSegunda), QUARTER(vDataSegunda), CONCAT(QUARTER(vDataSegunda), 'º Trimestre'), CONCAT(YEAR(vDataSegunda), '/T', QUARTER(vDataSegunda)), MONTH(vDataSegunda),
                CASE MONTH(vDataSegunda) WHEN 1 THEN 'Janeiro' WHEN 2 THEN 'Fevereiro' WHEN 3 THEN 'Março' WHEN 4 THEN 'Abril' WHEN 5 THEN 'Maio' WHEN 6 THEN 'Junho' WHEN 7 THEN 'Julho' WHEN 8 THEN 'Agosto' WHEN 9 THEN 'Setembro' WHEN 10 THEN 'Outubro' WHEN 11 THEN 'Novembro' WHEN 12 THEN 'Dezembro' END,
                CASE MONTH(vDataSegunda) WHEN 1 THEN 'Jan' WHEN 2 THEN 'Fev' WHEN 3 THEN 'Mar' WHEN 4 THEN 'Abr' WHEN 5 THEN 'Mai' WHEN 6 THEN 'Jun' WHEN 7 THEN 'Jul' WHEN 8 THEN 'Ago' WHEN 9 THEN 'Set' WHEN 10 THEN 'Out' WHEN 11 THEN 'Nov' WHEN 12 THEN 'Dez' END,
                DATE_FORMAT(vDataSegunda, '%Y-%m'), WEEK(vDataSegunda, 1),
                ((DAYOFMONTH(vDataSegunda) - 1) DIV 7) + 1,
                CONCAT(LEFT(YEARWEEK(vDataSegunda, 1), 4), '-S', RIGHT(YEARWEEK(vDataSegunda, 1), 2)),
                
                -- Dia do Mês Comercial
                ((DAYOFMONTH(vDataSegunda) - 1) DIV 7) * 7 + WEEKDAY(vDataCorrente) + 1,
                NULL, -- <<< NASCE NULL AQUI, PREENCHIDO NA ETAPA 4.5
                
                (YEAR(vDataCorrente) - YEAR(vHoje)),
                (YEAR(vDataCorrente) - YEAR(vHoje)) * 12 + (MONTH(vDataCorrente) - MONTH(vHoje)),
                (DATEDIFF(vDataSegunda, DATE_ADD(vHoje, INTERVAL -WEEKDAY(vHoje) DAY)) DIV 7),
                
                IF((WEEKDAY(vDataCorrente) + 1) IN (6, 7), TRUE, FALSE), IF((WEEKDAY(vDataCorrente) + 1) IN (6, 7), FALSE, TRUE),
                FALSE, FALSE, IF(DAYOFMONTH(vDataCorrente) = 1, TRUE, FALSE), IF(LAST_DAY(vDataCorrente) = vDataCorrente, TRUE, FALSE)
            );
            
            SET vDataCorrente = DATE_ADD(vDataCorrente, INTERVAL 1 DAY);
            
        END WHILE;

        -- ====================================================================
        -- ETAPA 4: A MÁGICA DA CURADORIA (Atualiza a tabela temporária)
        -- ====================================================================
        UPDATE temp_DimTempo dim
        INNER JOIN DATAMAT_DW.tbAuxFeriados fer ON dim.DataCompleta = fer.DataFeriado
        SET 
            dim.FlagFeriado = TRUE,
            dim.FlagFacultativo = fer.FlagFacultativo,
            dim.NomeEvento = fer.NomeFeriado,
            dim.TipoEvento = IF(fer.FlagFacultativo = TRUE, 'Ponto Facultativo', 'Feriado Obrigatório'),
            dim.FlagDiaUtil = FALSE;
    
    COMMIT;

    -- ====================================================================
    -- ETAPA 4.5: CÁLCULO DO DIA ÚTIL SEQUENCIAL COMERCIAL
    -- ====================================================================
    -- Executado estritamente aqui porque a Etapa 4 acabou de descontar os feriados.
    -- Numera apenas os dias trabalhados, reiniciando a contagem a cada AnoMesComercial.
    START TRANSACTION;

        DROP TEMPORARY TABLE IF EXISTS temp_SeqAux;
        CREATE TEMPORARY TABLE temp_SeqAux AS
        SELECT 
            IdTempo,
            ROW_NUMBER() OVER(
                PARTITION BY AnoMesComercial 
                ORDER BY DataCompleta ASC
            ) AS SeqUtil
        FROM temp_DimTempo
        WHERE FlagDiaUtil = TRUE AND IdTempo > 0;

        ALTER TABLE temp_SeqAux ADD PRIMARY KEY (IdTempo);

        UPDATE temp_DimTempo dim
        INNER JOIN temp_SeqAux aux ON dim.IdTempo = aux.IdTempo
        SET dim.DiaUtilSequencial = aux.SeqUtil;

        DROP TEMPORARY TABLE IF EXISTS temp_SeqAux;

    COMMIT;

    -- ====================================================================
    -- ETAPA 5: MIGRAÇÃO DINÂMICA (Apenas 3 comandos no banco do cliente!)
    -- ====================================================================
    
    -- Dropa a tabela no banco destino
    SET @sql_drop = CONCAT('DROP TABLE IF EXISTS `', pNomeBanco, '`.`tbDimTempo`;');
    PREPARE stmt_drop FROM @sql_drop;
    EXECUTE stmt_drop;
    DEALLOCATE PREPARE stmt_drop;

    -- Cria a tabela clonando a estrutura da temporária
    SET @sql_create = CONCAT('CREATE TABLE `', pNomeBanco, '`.`tbDimTempo` LIKE temp_DimTempo;');
    PREPARE stmt_create FROM @sql_create;
    EXECUTE stmt_create;
    DEALLOCATE PREPARE stmt_create;

    -- Insere todos os registros prontos de uma vez só!
    SET @sql_insert = CONCAT('INSERT INTO `', pNomeBanco, '`.`tbDimTempo` SELECT * FROM temp_DimTempo;');
    PREPARE stmt_insert FROM @sql_insert;
    EXECUTE stmt_insert;
    DEALLOCATE PREPARE stmt_insert;

    -- Limpa a temporária da memória
    DROP TEMPORARY TABLE IF EXISTS temp_DimTempo;

    SET @@SESSION.sql_safe_updates = v_old_sql_safe_updates;

    SELECT CONCAT('Sucesso! Tabela tbDimTempo populada no banco `', pNomeBanco, '` de ', pDataInicio, ' a ', pDataFim, '.') AS 'Status';

END