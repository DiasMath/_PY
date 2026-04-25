CREATE DEFINER=`dm_matheus`@`%` PROCEDURE `spAuxiliar_InsereNaoInformado`(
    IN pNomeTabela VARCHAR(100),
    IN pNomeColunaId VARCHAR(100),
    IN pNomeColunaCodigo VARCHAR(100),
    IN pNomeColunaDescricao VARCHAR(100)
)
BEGIN
    -- Salva o modo SQL atual
    SET @old_sql_mode = @@sql_mode;
    -- Define o modo que permite a inserção de 0 em campos AUTO_INCREMENT
    SET @@sql_mode = 'NO_AUTO_VALUE_ON_ZERO';

    -- Prepara o comando SQL dinâmico
    SET @sql = CONCAT(
        'INSERT IGNORE INTO ', pNomeTabela, 
        ' (', pNomeColunaId, ', ', pNomeColunaCodigo, ', ', pNomeColunaDescricao, ')',
        ' VALUES (0, ''N/I'', ''(N/I) - Não Informado'');'
    );

    -- Executa o comando
    PREPARE stmt FROM @sql;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;

    -- Garante que o próximo registro AUTO_INCREMENT comece do 1
    SET @sql_alter = CONCAT('ALTER TABLE ', pNomeTabela, ' AUTO_INCREMENT = 1;');
    PREPARE stmt_alter FROM @sql_alter;
    EXECUTE stmt_alter;
    DEALLOCATE PREPARE stmt_alter;

    -- Restaura o modo SQL original
    SET @@sql_mode = @old_sql_mode;

END