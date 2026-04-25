CREATE DEFINER=`dm_matheus`@`%` PROCEDURE `spSetup_DimTempo`(IN pDataInicio DATE, IN pDataFim DATE)
BEGIN
    -- ====================================================================
    -- Procedure: spSetup_DimTempo
    -- Propósito: Cria e popula a tabela de dimensão de Tempo (Calendário).
    -- Autor: Jorge, seu Mentor de BI
    -- ====================================================================

    -- ETAPA 1: DECLARAÇÕES
    -- Todas as declarações DEVEM vir primeiro, antes de qualquer outra lógica.
    DECLARE vDataCorrente DATE;
    
    -- Handler de erro para garantir o ROLLBACK em caso de falha.
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    -- ====================================================================
    -- ETAPA 2: LÓGICA DA PROCEDURE
    -- Agora, com as declarações feitas, podemos começar a lógica.
    -- ====================================================================
    
    -- >> CORREÇÃO AQUI <<
    -- A atribuição da variável foi movida para depois de todas as declarações.
    SET vDataCorrente = pDataInicio;

    -- Sinaliza o início do processo
    SELECT 'Iniciando a recriação e carga da tabela tbDimTempo...' AS 'Status';

    -- Apaga a tabela se ela já existir, para garantir um começo limpo.
    DROP TABLE IF EXISTS tbDimTempo;

    -- Cria a estrutura da tabela tbDimTempo.
    CREATE TABLE `tbDimTempo` (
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
      `AnoSemana` VARCHAR(8) NOT NULL,
      `DiaMes` TINYINT NOT NULL,
      `DiaAno` SMALLINT NOT NULL,
      `DiaSemana` TINYINT NOT NULL,
      `NomeDiaSemana` VARCHAR(20) NOT NULL,
      `NomeDiaSemanaAbrev` CHAR(3) NOT NULL,
      `FlagFinalDeSemana` BOOLEAN NOT NULL,
      `FlagDiaUtil` BOOLEAN NOT NULL,
      `FlagFeriado` BOOLEAN NOT NULL DEFAULT FALSE,
      `FlagInicioDeMes` BOOLEAN NOT NULL,
      `FlagFimDeMes` BOOLEAN NOT NULL,
      `NomeEvento` VARCHAR(100) NULL,
      `TipoEvento` VARCHAR(50) NULL,
      PRIMARY KEY (`IdTempo`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

    -- Inicia a transação para garantir a atomicidade da carga
    START TRANSACTION;

        -- Inserir o Membro "Data Não Informada" (ID=0)
        INSERT INTO tbDimTempo (
            IdTempo, DataCompleta, Ano, TrimestreAno, NomeTrimestre, AnoTrimestre, MesAno, NomeMes, NomeMesAbrev, AnoMes,
            SemanaAno, AnoSemana, DiaMes, DiaAno, DiaSemana, NomeDiaSemana, NomeDiaSemanaAbrev,
            FlagFinalDeSemana, FlagDiaUtil, FlagFeriado, FlagInicioDeMes, FlagFimDeMes
        ) VALUES (
            0, "1900-01-01", 0, 0, 'N/I', 'N/I', 0, 'N/I', 'N/I', 'N/I', 0, 'N/I', 0, 0, 0, 'N/I', 'N/I',
            FALSE, FALSE, FALSE, FALSE, FALSE
        );

        -- Loop para popular o calendário dia a dia
        WHILE vDataCorrente <= pDataFim DO
        
            INSERT INTO tbDimTempo (
                IdTempo, DataCompleta, Ano, TrimestreAno, NomeTrimestre, AnoTrimestre, MesAno, NomeMes, NomeMesAbrev, AnoMes,
                SemanaAno, AnoSemana, DiaMes, DiaAno, DiaSemana, NomeDiaSemana, NomeDiaSemanaAbrev,
                FlagFinalDeSemana, FlagDiaUtil, FlagFeriado, FlagInicioDeMes, FlagFimDeMes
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
                CONCAT(YEAR(vDataCorrente), '-S', LPAD(WEEKOFYEAR(vDataCorrente), 2, '0')),
                DAYOFMONTH(vDataCorrente),
                DAYOFYEAR(vDataCorrente),
                DAYOFWEEK(vDataCorrente),
                CASE DAYOFWEEK(vDataCorrente)
                    WHEN 1 THEN 'Domingo' WHEN 2 THEN 'Segunda-feira' WHEN 3 THEN 'Terça-feira'
                    WHEN 4 THEN 'Quarta-feira' WHEN 5 THEN 'Quinta-feira' WHEN 6 THEN 'Sexta-feira'
                    WHEN 7 THEN 'Sábado'
                END,
                CASE DAYOFWEEK(vDataCorrente)
                    WHEN 1 THEN 'Dom' WHEN 2 THEN 'Seg' WHEN 3 THEN 'Ter'
                    WHEN 4 THEN 'Qua' WHEN 5 THEN 'Qui' WHEN 6 THEN 'Sex'
                    WHEN 7 THEN 'Sáb'
                END,
                IF(DAYOFWEEK(vDataCorrente) IN (1, 7), TRUE, FALSE),
                IF(DAYOFWEEK(vDataCorrente) IN (1, 7), FALSE, TRUE),
                FALSE, -- FlagFeriado (pode ser enriquecido depois)
                IF(DAYOFMONTH(vDataCorrente) = 1, TRUE, FALSE),
                IF(LAST_DAY(vDataCorrente) = vDataCorrente, TRUE, FALSE)
            );
            
            SET vDataCorrente = DATE_ADD(vDataCorrente, INTERVAL 1 DAY);
            
        END WHILE;
    
    COMMIT;

    -- Sinaliza a conclusão do processo
    SELECT CONCAT('Tabela tbDimTempo populada com o intervalo de ', pDataInicio, ' a ', pDataFim, '.') AS 'Status';

END