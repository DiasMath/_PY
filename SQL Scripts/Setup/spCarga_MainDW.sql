CREATE DEFINER=`dm_matheus`@`%` PROCEDURE `spCarga_MainDW`()
BEGIN
-- =========================================================================
    -- 1. DECLARAÇÃO DE VARIÁVEIS
    -- =========================================================================
    DECLARE vDataInicio DATE;
    DECLARE vDataFim DATE;

    -- =========================================================================
    -- 2. TRATAMENTO DE ERROS
    -- =========================================================================
    DECLARE exit handler for sqlexception
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    -- =========================================================================
    -- 3. INTELIGÊNCIA DE CALENDÁRIO
    -- =========================================================================
    SET vDataFim = CURDATE(); -- O Fim é sempre "Hoje"

    -- 1 = Domingo
    IF DAYOFWEEK(CURDATE()) = 1 THEN
        SET vDataInicio = '2025-01-01'; # Colocar data de inicio do histórico da carga.
    ELSE
        SET vDataInicio = DATE_SUB(CURDATE(), INTERVAL 90 DAY);
    END IF;

    -- =========================================================================
    -- 4. INÍCIO DA TRANSAÇÃO
    -- =========================================================================
    START TRANSACTION;

        -- 			--- CARGA DE DIMENSÕES ---
        CALL `DATAMAT_DW`.`spSetup_DimTempo`('CLIENTE_DW', '2020-01-01', '2035-12-31');
        CALL `BancoCliente_DW`.`spCarga_Dim`();
        CALL `BancoCliente_DW`.`spCarga_Dim`();
        
		-- 			--- TABELAS BRIDGE ---
        CALL `BancoCliente_DW`.`spCarga_Bridge`();

        -- 			--- CARGA DE FATOS ---
        CALL `BancoCliente_DW`.`spCarga_Fato`(); # Sem parâmetros de data
        CALL `BancoCliente_DW`.`spCarga_Fato`(vDataInicio, vDataFim); # Com parâmetros de data

    -- =========================================================================
    -- 5. SUCESSO
    -- =========================================================================
    COMMIT;
END