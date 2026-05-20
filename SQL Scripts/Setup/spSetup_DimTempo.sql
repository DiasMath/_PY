CREATE DEFINER=`dm_matheus`@`%` PROCEDURE `spSetup_DimTempo`(IN pDataInicio DATE, IN pDataFim DATE)
    COMMENT 'Criação da DimTempo (Padrão ISO + Dia Curto + Curadoria Cross-Database)'
BEGIN
    -- ====================================================================
    -- Procedure: spSetup_DimTempo
    -- Propósito: Cria e popula a tabela de dimensão de Tempo (Calendário).
    --            Implementa o padrão ISO (Segunda=1), dias curtos e 
    --            lê os feriados do DATAMAT_DW para gravar no LOJAJUNTOS_DW.
    -- ====================================================================

    -- ====================================================================
    -- ETAPA 1: DECLARAÇÕES E CONTROLE DE ERROS
    -- Todas as declarações DEVEM vir primeiro, antes de qualquer outra lógica.
    -- ====================================================================
    DECLARE v_old_sql_safe_updates INT;
    DECLARE vDataCorrente DATE;
    
    -- Handler de erro para garantir o ROLLBACK em caso de falha.
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        SET @@SESSION.sql_safe_updates = v_old_sql_safe_updates;
        ROLLBACK;
        RESIGNAL;
    END;

    -- Salva o status de atualizações seguras e desativa para permitir o UPDATE da Etapa 3
    SET v_old_sql_safe_updates = @@SESSION.sql_safe_updates;
    SET @@SESSION.sql_safe_updates = 0;
    
    -- A atribuição da variável com a data inicial
    SET vDataCorrente = pDataInicio;

    -- Sinaliza o início do processo no log
    SELECT 'Iniciando a recriação e carga da tabela tbDimTempo...' AS 'Status';

    -- Apaga a tabela no banco do Cliente se ela já existir, para garantir um começo limpo.
    DROP TABLE IF EXISTS LOJAJUNTOS_DW.tbDimTempo;

    -- Cria a estrutura completa da tabela tbDimTempo no banco do Cliente.
    CREATE TABLE LOJAJUNTOS_DW.`tbDimTempo` (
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
      `FlagFinalDeSemana` BOOLEAN NOT NULL,
      `FlagDiaUtil` BOOLEAN NOT NULL,
      `FlagFeriado` BOOLEAN NOT NULL DEFAULT FALSE,
      `FlagFacultativo` BOOLEAN NOT NULL DEFAULT FALSE,
      `FlagInicioDeMes` BOOLEAN NOT NULL,
      `FlagFimDeMes` BOOLEAN NOT NULL,
      `NomeEvento` VARCHAR(100) NULL,
      `TipoEvento` VARCHAR(50) NULL,
      PRIMARY KEY (`IdTempo`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

    -- Inicia a transação para garantir a atomicidade da carga
    START TRANSACTION;

        -- ====================================================================
        -- ETAPA 2: POPULAR O CALENDÁRIO BASE
        -- ====================================================================
        
        -- Inserir o Membro "Data Não Informada" (ID=0) para proteger a integridade referencial do DW
        INSERT INTO LOJAJUNTOS_DW.tbDimTempo (
            IdTempo, DataCompleta, Ano, TrimestreAno, NomeTrimestre, AnoTrimestre, MesAno, NomeMes, NomeMesAbrev, AnoMes,
            SemanaAno, SemanaMes, AnoSemana, DiaMes, DiaAno, DiaSemana, NomeDiaSemana, NomeDiaSemanaCurto, NomeDiaSemanaAbrev,
            FlagFinalDeSemana, FlagDiaUtil, FlagFeriado, FlagFacultativo, FlagInicioDeMes, FlagFimDeMes
        ) VALUES (
            0, "1900-01-01", 0, 0, 'N/I', 'N/I', 0, 'N/I', 'N/I', 'N/I', 0, 0, 'N/I', 0, 0, 0, 'N/I', 'N/I', 'N/I',
            FALSE, FALSE, FALSE, FALSE, FALSE, FALSE
        );

        -- Loop para popular o calendário dia a dia, de DataInicio até DataFim
        WHILE vDataCorrente <= pDataFim DO
        
            INSERT INTO LOJAJUNTOS_DW.tbDimTempo (
                IdTempo, DataCompleta, Ano, TrimestreAno, NomeTrimestre, AnoTrimestre, MesAno, NomeMes, NomeMesAbrev, AnoMes,
                SemanaAno, SemanaMes, AnoSemana, DiaMes, DiaAno, DiaSemana, NomeDiaSemana, NomeDiaSemanaCurto, NomeDiaSemanaAbrev,
                FlagFinalDeSemana, FlagDiaUtil, FlagFeriado, FlagFacultativo, FlagInicioDeMes, FlagFimDeMes
            ) VALUES (
                YEAR(vDataCorrente) * 10000 + MONTH(vDataCorrente) * 100 + DAY(vDataCorrente),
                vDataCorrente,
                YEAR(vDataCorrente),
                QUARTER(vDataCorrente),
                CONCAT(QUARTER(vDataCorrente), 'º Trimestre'),
                CONCAT(YEAR(vDataCorrente), '/T', QUARTER(vDataCorrente)),
                MONTH(vDataCorrente),
                CASE MONTH(vDataCorrente)
                    WHEN 1 THEN 'Janeiro' WHEN 2 THEN 'Fevereiro' WHEN 3 THEN 'Março'
                    WHEN 4 THEN 'Abril' WHEN 5 THEN 'Maio' WHEN 6 THEN 'Junho'
                    WHEN 7 THEN 'Julho' WHEN 8 THEN 'Agosto' WHEN 9 THEN 'Setembro'
                    WHEN 10 THEN 'Outubro' WHEN 11 THEN 'Novembro' WHEN 12 THEN 'Dezembro'
                END,
                CASE MONTH(vDataCorrente)
                    WHEN 1 THEN 'Jan' WHEN 2 THEN 'Fev' WHEN 3 THEN 'Mar'
                    WHEN 4 THEN 'Abr' WHEN 5 THEN 'Mai' WHEN 6 THEN 'Jun'
                    WHEN 7 THEN 'Jul' WHEN 8 THEN 'Ago' WHEN 9 THEN 'Set'
                    WHEN 10 THEN 'Out' WHEN 11 THEN 'Nov' WHEN 12 THEN 'Dez'
                END,
                DATE_FORMAT(vDataCorrente, '%Y-%m'),
                WEEKOFYEAR(vDataCorrente),
                FLOOR((DAYOFMONTH(vDataCorrente) - 1 + WEEKDAY(DATE_FORMAT(vDataCorrente, '%Y-%m-01'))) / 7) + 1,
                CONCAT(YEAR(vDataCorrente), '-S', LPAD(WEEKOFYEAR(vDataCorrente), 2, '0')),
                DAYOFMONTH(vDataCorrente),
                DAYOFYEAR(vDataCorrente),
                
                -- Lógica Padrão ISO (Segunda = 1, Domingo = 7)
                WEEKDAY(vDataCorrente) + 1,
                CASE WEEKDAY(vDataCorrente) + 1
                    WHEN 1 THEN 'Segunda-feira' WHEN 2 THEN 'Terça-feira' WHEN 3 THEN 'Quarta-feira'
                    WHEN 4 THEN 'Quinta-feira' WHEN 5 THEN 'Sexta-feira' WHEN 6 THEN 'Sábado'
                    WHEN 7 THEN 'Domingo'
                END,
                
                -- Dia Curto (Sem o "Feira" para melhorar a visualização nos eixos do Power BI)
                CASE WEEKDAY(vDataCorrente) + 1
                    WHEN 1 THEN 'Segunda' WHEN 2 THEN 'Terça' WHEN 3 THEN 'Quarta'
                    WHEN 4 THEN 'Quinta' WHEN 5 THEN 'Sexta' WHEN 6 THEN 'Sábado'
                    WHEN 7 THEN 'Domingo'
                END,

                CASE WEEKDAY(vDataCorrente) + 1
                    WHEN 1 THEN 'Seg' WHEN 2 THEN 'Ter' WHEN 3 THEN 'Qua'
                    WHEN 4 THEN 'Qui' WHEN 5 THEN 'Sex' WHEN 6 THEN 'Sáb'
                    WHEN 7 THEN 'Dom'
                END,
                
                -- Finais de Semana: Sábado (6) e Domingo (7)
                IF((WEEKDAY(vDataCorrente) + 1) IN (6, 7), TRUE, FALSE),
                -- Dias Úteis Base: Segunda(1) a Sexta(5) nascem como TRUE. A Etapa 3 ajusta os Feriados.
                IF((WEEKDAY(vDataCorrente) + 1) IN (6, 7), FALSE, TRUE),
                FALSE, -- FlagFeriado nasce FALSE
                FALSE, -- FlagFacultativo nasce FALSE
                IF(DAYOFMONTH(vDataCorrente) = 1, TRUE, FALSE),
                IF(LAST_DAY(vDataCorrente) = vDataCorrente, TRUE, FALSE)
            );
            
            -- Incrementa o laço para o próximo dia
            SET vDataCorrente = DATE_ADD(vDataCorrente, INTERVAL 1 DAY);
            
        END WHILE;

        -- ====================================================================
        -- ETAPA 3: A MÁGICA DA CURADORIA (CROSS-DATABASE)
        -- ====================================================================
        -- Lê da tbAuxFeriados no banco DATAMAT_DW e atualiza a DimTempo no LOJAJUNTOS_DW
        -- O que der match é classificado como Feriado ou Facultativo e deixa de ser Dia Útil.
        UPDATE LOJAJUNTOS_DW.tbDimTempo dim
        INNER JOIN DATAMAT_DW.tbAuxFeriados fer ON dim.DataCompleta = fer.DataFeriado
        SET 
            dim.FlagFeriado = TRUE,
            dim.FlagFacultativo = fer.FlagFacultativo,
            dim.NomeEvento = fer.NomeFeriado,
            dim.TipoEvento = IF(fer.FlagFacultativo = TRUE, 'Ponto Facultativo', 'Feriado Obrigatório'),
            
            -- Desliga o dia útil se a data constar no calendário de feriados
            dim.FlagDiaUtil = FALSE;
    
    COMMIT;

    -- Devolve a configuração de updates do banco para o padrão
    SET @@SESSION.sql_safe_updates = v_old_sql_safe_updates;

    -- Sinaliza a conclusão do processo
    SELECT CONCAT('Tabela tbDimTempo populada com o intervalo de ', pDataInicio, ' a ', pDataFim, '.') AS 'Status';

END