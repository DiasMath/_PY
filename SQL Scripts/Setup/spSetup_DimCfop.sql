CREATE DEFINER=`dm_matheus`@`%` PROCEDURE `spSetup_DimCfop`()
BEGIN
    -- ====================================================================
    -- Procedure: spSetup_DimCfop
    -- Propósito: Cria, popula e enriquece a tabela de dimensão de CFOP.
    --            Projetada para ser executada em um novo ambiente de cliente.
    -- Autor:     Jorge, seu Mentor de BI
    -- Versão:    2.3 - Adicionados CFOPs da Fato e membro desconhecido (CFOP 0)
    -- ====================================================================
    
    -- Armazena o estado atual do safe update e o desabilita para a execução
    SET @OLD_SQL_SAFE_UPDATES = @@SQL_SAFE_UPDATES;
    SET SQL_SAFE_UPDATES = 0;

    -- Sinaliza o início do processo
    SELECT 'Iniciando a recriação e carga da tabela tbDimCfop (v2.3)...' AS 'Status';

    -- ETAPA 1: Apaga a tabela se ela já existir
    DROP TABLE IF EXISTS tbDimCfop;

    -- ETAPA 2: Cria a estrutura final da tabela
    CREATE TABLE `tbDimCfop` (
      `IdCfop` int NOT NULL AUTO_INCREMENT,
      `CodCfop` varchar(4) NOT NULL,
      `DescricaoCfop` varchar(1000) NOT NULL,
      `NaturezaCfop` varchar(50) DEFAULT NULL,
      `ClasseOperacao` varchar(50) NOT NULL DEFAULT 'Não Classificado',
      `GeraReceitaBruta` varchar(3) NOT NULL DEFAULT 'Não',
      PRIMARY KEY (`IdCfop`),
      UNIQUE KEY `uk_CodCfop` (`CodCfop`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

    SET sql_mode = 'NO_AUTO_VALUE_ON_ZERO';
    CALL spAuxiliar_InsereNaoInformado('LOJAJUNTOS_DW.tbDimCfop', 'IdCfop', 'CodCfop', 'DescricaoCfop');
    SET sql_mode = '';

    -- ETAPA 3: Insere a lista completa de códigos CFOP
    INSERT INTO tbDimCfop (CodCfop, DescricaoCfop, NaturezaCfop) VALUES
        -- LISTA BASE COMPLETA
        ('1101', 'Compra para industrialização ou produção rural', 'Entrada'),
        ('1102', 'Compra para comercialização', 'Entrada'),
        ('1111', 'Compra para industrialização de mercadoria recebida anteriormente em consignação industrial', 'Entrada'),
        ('1113', 'Compra para comercialização, de mercadoria recebida anteriormente em consignação mercantil', 'Entrada'),
        ('1116', 'Compra para industrialização ou produção rural originada de encomenda para recebimento futuro', 'Entrada'),
        ('1117', 'Compra para comercialização originada de encomenda para recebimento futuro', 'Entrada'),
        ('1118', 'Compra de mercadoria para comercialização pelo adquirente originário, entregue pelo vendedor remetente ao destinatário, em venda à ordem', 'Entrada'),
        ('1120', 'Compra para industrialização, em venda à ordem, já recebida do vendedor remetente', 'Entrada'),
        ('1121', 'Compra para comercialização, em venda à ordem, já recebida do vendedor remetente', 'Entrada'),
        ('1122', 'Compra para industrialização em que a mercadoria foi remetida pelo fornecedor ao industrializador sem transitar pelo estabelecimento adquirente', 'Entrada'),
        ('1124', 'Industrialização efetuada por outra empresa', 'Entrada'),
        ('1125', 'Industrialização efetuada por outra empresa quando a mercadoria remetida para utilização no processo de industrialização não transitou pelo estabelecimento adquirente da mercadoria', 'Entrada'),
        ('1126', 'Compra para utilização na prestação de serviço sujeita ao ICMS', 'Entrada'),
        ('1128', 'Compra para utilização na prestação de serviço sujeita ao ISSQN', 'Entrada'),
        ('1201', 'Devolução de venda de produção do estabelecimento', 'Entrada'),
        ('1202', 'Devolução de venda de mercadoria adquirida ou recebida de terceiros', 'Entrada'),
        ('1203', 'Devolução de venda de produção do estabelecimento, destinada à Zona Franca de Manaus ou Áreas de Livre Comércio', 'Entrada'),
        ('1204', 'Devolução de venda de mercadoria adquirida ou recebida de terceiros, destinada à Zona Franca de Manaus ou Áreas de Livre Comércio', 'Entrada'),
        ('1205', 'Anulação de valor relativo à prestação de serviço de comunicação', 'Entrada'),
        ('1206', 'Anulação de valor relativo à prestação de serviço de transporte', 'Entrada'),
        ('1207', 'Anulação de valor relativo à venda de energia elétrica', 'Entrada'),
        ('1208', 'Devolução de produção do estabelecimento, remetida em transferência', 'Entrada'),
        ('1209', 'Devolução de mercadoria adquirida ou recebida de terceiros, remetida em transferência', 'Entrada'),
        ('1251', 'Compra de energia elétrica para distribuição ou comercialização', 'Entrada'),
        ('1252', 'Compra de energia elétrica por estabelecimento industrial', 'Entrada'),
        ('1253', 'Compra de energia elétrica por estabelecimento comercial', 'Entrada'),
        ('1301', 'Aquisição de serviço de comunicação para execução de serviço da mesma natureza', 'Entrada'),
        ('1302', 'Aquisição de serviço de comunicação por estabelecimento industrial', 'Entrada'),
        ('1303', 'Aquisição de serviço de comunicação por estabelecimento comercial', 'Entrada'),
        ('1351', 'Aquisição de serviço de transporte para execução de serviço da mesma natureza', 'Entrada'),
        ('1352', 'Aquisição de serviço de transporte por estabelecimento industrial', 'Entrada'),
        ('1353', 'Aquisição de serviço de transporte por estabelecimento comercial', 'Entrada'),
        ('1360', 'Aquisição de serviço de transporte por contribuinte-substituto em relação ao serviço de transporte', 'Entrada'),
        ('1401', 'Compra para industrialização ou produção rural em operação com mercadoria sujeita a ST', 'Entrada'),
        ('1403', 'Compra para comercialização em operação com mercadoria sujeita a ST', 'Entrada'),
        ('1406', 'Compra de bem para o ativo imobilizado cuja mercadoria está sujeita a ST', 'Entrada'),
        ('1407', 'Compra de mercadoria para uso ou consumo cuja mercadoria está sujeita a ST', 'Entrada'),
        ('1408', 'Transferência para industrialização ou produção rural em operação com mercadoria sujeita a ST', 'Entrada'),
        ('1409', 'Transferência para comercialização em operação com mercadoria sujeita a ST', 'Entrada'),
        ('1410', 'Devolução de venda de produção do estabelecimento em operação com mercadoria sujeita a ST', 'Entrada'),
        ('1411', 'Devolução de venda de mercadoria adquirida ou recebida de terceiros em operação com mercadoria sujeita a ST', 'Entrada'),
        ('1501', 'Entrada de mercadoria recebida com fim específico de exportação', 'Entrada'),
        ('1503', 'Entrada decorrente de devolução de produto remetido com fim específico de exportação, de produção do estabelecimento', 'Entrada'),
        ('1504', 'Entrada decorrente de devolução de mercadoria remetida com fim específico de exportação, adquirida ou recebida de terceiros', 'Entrada'),
        ('1551', 'Compra de bem para o ativo imobilizado', 'Entrada'),
        ('1552', 'Transferência de bem do ativo imobilizado', 'Entrada'),
        ('1553', 'Devolução de venda de bem do ativo imobilizado', 'Entrada'),
        ('1556', 'Compra de material para uso ou consumo', 'Entrada'),
        ('1557', 'Transferência de material para uso ou consumo', 'Entrada'),
        ('1603', 'Ressarcimento de ICMS retido por substituição tributária', 'Entrada'),
        ('1651', 'Entrada de combustível ou lubrificante para industrialização', 'Entrada'),
        ('1652', 'Entrada de combustível ou lubrificante para comercialização', 'Entrada'),
        ('1653', 'Entrada de combustível ou lubrificante para consumo', 'Entrada'),
        ('1901', 'Entrada para industrialização por encomenda', 'Entrada'),
        ('1902', 'Retorno de mercadoria remetida para industrialização por encomenda', 'Entrada'),
        ('1903', 'Entrada de mercadoria remetida para industrialização e não aplicada no referido processo', 'Entrada'),
        ('1904', 'Retorno de remessa para venda fora do estabelecimento', 'Entrada'),
        ('1905', 'Entrada de mercadoria recebida para depósito em depósito fechado ou armazém geral', 'Entrada'),
        ('1908', 'Entrada de bem por conta de contrato de comodato', 'Entrada'),
        ('1909', 'Retorno de bem remetido por conta de contrato de comodato', 'Entrada'),
        ('1910', 'Entrada de bonificação, doação ou brinde', 'Entrada'),
        ('1912', 'Entrada de mercadoria ou bem recebido para demonstração', 'Entrada'),
        ('1914', 'Retorno de mercadoria ou bem remetido para exposição ou feira', 'Entrada'),
        ('1915', 'Entrada de mercadoria ou bem recebido para conserto ou reparo', 'Entrada'),
        ('1916', 'Retorno de mercadoria ou bem remetido para conserto ou reparo', 'Entrada'),
        ('1917', 'Entrada de mercadoria recebida em consignação mercantil ou industrial', 'Entrada'),
        ('1922', 'Lançamento efetuado a título de simples faturamento decorrente de compra para recebimento futuro', 'Entrada'),
        ('1949', 'Outra entrada de mercadoria ou prestação de serviço não especificada', 'Entrada'),
        ('2101', 'Compra para industrialização ou produção rural', 'Entrada Interestadual'),
        ('2102', 'Compra para comercialização', 'Entrada Interestadual'),
        ('2124', 'Industrialização efetuada por outra empresa', 'Entrada Interestadual'),
        ('2126', 'Compra para utilização na prestação de serviço sujeita ao ICMS', 'Entrada Interestadual'),
        ('2201', 'Devolução de venda de produção do estabelecimento', 'Entrada Interestadual'),
        ('2202', 'Devolução de venda de mercadoria adquirida ou recebida de terceiros', 'Entrada Interestadual'),
        ('2205', 'Anulação de valor relativo à prestação de serviço de comunicação', 'Entrada Interestadual'),
        ('2206', 'Anulação de valor relativo à prestação de serviço de transporte', 'Entrada Interestadual'),
        ('2352', 'Aquisição de serviço de transporte por estabelecimento industrial', 'Entrada Interestadual'),
        ('2353', 'Aquisição de serviço de transporte por estabelecimento comercial', 'Entrada Interestadual'),
        ('2401', 'Compra para industrialização ou produção rural em operação com mercadoria sujeita a ST', 'Entrada Interestadual'),
        ('2403', 'Compra para comercialização em operação com mercadoria sujeita a ST', 'Entrada Interestadual'),
        ('2407', 'Compra de mercadoria para uso ou consumo cuja mercadoria está sujeita a ST', 'Entrada Interestadual'),
        ('2411', 'Devolução de venda de mercadoria adquirida ou recebida de terceiros em operação com mercadoria sujeita a ST', 'Entrada Interestadual'),
        ('2551', 'Compra de bem para o ativo imobilizado', 'Entrada Interestadual'),
        ('2556', 'Compra de material para uso ou consumo', 'Entrada Interestadual'),
        ('2652', 'Entrada de combustível ou lubrificante para comercialização', 'Entrada Interestadual'),
        ('2653', 'Entrada de combustível ou lubrificante para consumo', 'Entrada Interestadual'),
        ('2901', 'Entrada para industrialização por encomenda', 'Entrada Interestadual'),
        ('2905', 'Entrada de mercadoria recebida para depósito em depósito fechado ou armazém geral', 'Entrada Interestadual'),
        ('2910', 'Entrada de bonificação, doação ou brinde', 'Entrada Interestadual'),
        ('2915', 'Entrada de mercadoria ou bem recebido para conserto ou reparo', 'Entrada Interestadual'),
        ('2949', 'Outra entrada de mercadoria ou prestação de serviço não especificada', 'Entrada Interestadual'),
        ('3101', 'Compra para industrialização ou produção rural', 'Entrada Exterior'),
        ('3102', 'Compra para comercialização', 'Entrada Exterior'),
        ('3201', 'Devolução de venda de produção do estabelecimento', 'Entrada Exterior'),
        ('3202', 'Devolução de venda de mercadoria adquirida ou recebida de terceiros', 'Entrada Exterior'),
        ('3551', 'Compra de bem para o ativo imobilizado', 'Entrada Exterior'),
        ('3556', 'Compra de material para uso ou consumo', 'Entrada Exterior'),
        ('3949', 'Outra entrada de mercadoria ou prestação de serviço não especificado', 'Entrada Exterior'),
        ('5101', 'Venda de produção do estabelecimento', 'Saída'),
        ('5102', 'Venda de mercadoria adquirida ou recebida de terceiros', 'Saída'),
        ('5103', 'Venda de produção do estabelecimento, efetuada fora do estabelecimento', 'Saída'),
        ('5104', 'Venda de mercadoria adquirida ou recebida de terceiros, efetuada fora do estabelecimento', 'Saída'),
        ('5116', 'Venda de produção do estabelecimento originada de encomenda para entrega futura', 'Saída'),
        ('5117', 'Venda de mercadoria adquirida ou recebida de terceiros, originada de encomenda para entrega futura', 'Saída'),
        ('5124', 'Industrialização efetuada para outra empresa', 'Saída'),
        ('5201', 'Devolução de compra para industrialização ou produção rural', 'Saída'),
        ('5202', 'Devolução de compra para comercialização', 'Saída'),
        ('5208', 'Devolução de mercadoria recebida em transferência para industrialização ou produção rural', 'Saída'),
        ('5210', 'Devolução de compra para utilização na prestação de serviço', 'Saída'),
        ('5352', 'Prestação de serviço de transporte a estabelecimento industrial', 'Saída'),
        ('5353', 'Prestação de serviço de transporte a estabelecimento comercial', 'Saída'),
        ('5401', 'Venda de produção do estabelecimento em operação com produto sujeito a ST, na condição de contribuinte substituto', 'Saída'),
        ('5403', 'Venda de mercadoria adquirida ou recebida de terceiros em operação com mercadoria sujeita a ST, na condição de contribuinte substituto', 'Saída'),
        ('5405', 'Venda de mercadoria adquirida ou recebida de terceiros em operação com mercadoria sujeita a ST, na condição de contribuinte substituído', 'Saída'),
        ('5411', 'Devolução de compra para comercialização em operação com mercadoria sujeita a ST', 'Saída'),
        ('5501', 'Remessa de produção do estabelecimento, com fim específico de exportação', 'Saída'),
        ('5502', 'Remessa de mercadoria adquirida ou recebida de terceiros, com fim específico de exportação', 'Saída'),
        ('5551', 'Venda de bem do ativo imobilizado', 'Saída'),
        ('5556', 'Devolução de compra de material de uso ou consumo', 'Saída'),
        ('5652', 'Venda de combustível ou lubrificante de produção do estabelecimento destinados à comercialização', 'Saída'),
        ('5656', 'Venda de combustível ou lubrificante adquirido ou recebido de terceiros destinados a consumo', 'Saída'),
        ('5901', 'Remessa para industrialização por encomenda', 'Saída'),
        ('5902', 'Retorno de mercadoria utilizada na industrialização por encomenda', 'Saída'),
        ('5904', 'Remessa para venda fora do estabelecimento', 'Saída'),
        ('5905', 'Remessa para depósito fechado ou armazém geral', 'Saída'),
        ('5908', 'Remessa de bem por conta de contrato de comodato', 'Saída'),
        ('5910', 'Remessa em bonificação, doação ou brinde', 'Saída'),
        ('5912', 'Remessa de mercadoria ou bem para demonstração', 'Saída'),
        ('5915', 'Remessa de mercadoria ou bem para conserto ou reparo', 'Saída'),
        ('5916', 'Retorno de mercadoria ou bem recebido para conserto ou reparo', 'Saída'),
        ('5917', 'Remessa de mercadoria em consignação mercantil ou industrial', 'Saída'),
        ('5922', 'Lançamento efetuado a título de simples faturamento decorrente de venda para entrega futura', 'Saída'),
        ('5927', 'Lançamento efetuado a título de baixa de estoque decorrente de perda, roubo ou deterioração', 'Saída'),
        ('5929', 'Lançamento efetuado em decorrência de emissão de documento fiscal relativo a operação ou prestação também registrada em equipamento Emissor de Cupom Fiscal - ECF', 'Saída'),
        ('5949', 'Outra saída de mercadoria ou prestação de serviço não especificado', 'Saída'),
        ('6101', 'Venda de produção do estabelecimento', 'Saída Interestadual'),
        ('6102', 'Venda de mercadoria adquirida ou recebida de terceiros', 'Saída Interestadual'),
        ('6108', 'Venda de mercadoria adquirida ou recebida de terceiros, destinada a não contribuinte', 'Saída Interestadual'),
        ('6116', 'Venda de produção do estabelecimento originada de encomenda para entrega futura', 'Saída Interestadual'),
        ('6117', 'Venda de mercadoria adquirida ou recebida de terceiros, originada de encomenda para entrega futura', 'Saída Interestadual'),
        ('6201', 'Devolução de compra para industrialização ou produção rural', 'Saída Interestadual'),
        ('6202', 'Devolução de compra para comercialização', 'Saída Interestadual'),
        ('6205', 'Anulação de valor relativo a aquisição de serviço de comunicação', 'Saída Interestadual'),
        ('6403', 'Venda de mercadoria adquirida ou recebida de terceiros em operação com mercadoria sujeita a ST, na condição de contribuinte substituto', 'Saída Interestadual'),
        ('6404', 'Venda de mercadoria sujeita a ST, cujo imposto já tenha sido retido anteriormente', 'Saída Interestadual'),
        ('6411', 'Devolução de compra para comercialização em operação com mercadoria sujeita a ST', 'Saída Interestadual'),
        ('6501', 'Remessa de produção do estabelecimento, com fim específico de exportação', 'Saída Interestadual'),
        ('6502', 'Remessa de mercadoria adquirida ou recebida de terceiros, com fim específico de exportação', 'Saída Interestadual'),
        ('6551', 'Venda de bem do ativo imobilizado', 'Saída Interestadual'),
        ('6556', 'Devolução de compra de material de uso ou consumo', 'Saída Interestadual'),
        ('6656', 'Venda de combustível ou lubrificante adquirido ou recebido de terceiros destinados a consumo', 'Saída Interestadual'),
        ('6901', 'Remessa para industrialização por encomenda', 'Saída Interestadual'),
        ('6902', 'Retorno de mercadoria utilizada na industrialização por encomenda', 'Saída Interestadual'),
        ('6905', 'Remessa para depósito fechado ou armazém geral', 'Saída Interestadual'),
        ('6909', 'Retorno de bem recebido por conta de contrato de comodato', 'Saída Interestadual'),
        ('6910', 'Remessa em bonificação, doação ou brinde', 'Saída Interestadual'),
        ('6915', 'Remessa de mercadoria ou bem para conserto ou reparo', 'Saída Interestadual'),
        ('6922', 'Lançamento efetuado a título de simples faturamento decorrente de venda para entrega futura', 'Saída Interestadual'),
        ('6933', 'Prestação de serviço tributado pelo ISSQN', 'Saída Interestadual'),
        ('6949', 'Outra saída de mercadoria ou prestação de serviço não especificado', 'Saída Interestadual'),
        ('7101', 'Venda de produção do estabelecimento', 'Saída Exterior'),
        ('7102', 'Venda de mercadoria adquirida ou recebida de terceiros', 'Saída Exterior'),
        ('7201', 'Devolução de compra para industrialização ou produção rural', 'Saída Exterior'),
        ('7501', 'Exportação de mercadorias recebidas com fim específico de exportação', 'Saída Exterior'),
        ('7949', 'Outra saída de mercadoria ou prestação de serviço não especificado', 'Saída Exterior'),

        -- NOVOS CFOPS ADICIONADOS DA SUA LISTA (v2.3)
        ('1415', 'Retorno de mercadoria adquirida ou recebida de terceiros, remetida para venda fora do estabelecimento em operação com mercadoria sujeita ao regime de ST', 'Entrada'),
        ('5105', 'Venda de mercadoria adquirida ou recebida de terceiros, que não deva por ali transitar', 'Saída'),
        ('5106', 'Venda de mercadoria adquirida ou recebida de terceiros, efetuada fora do estabelecimento', 'Saída'),
        ('5119', 'Venda de mercadoria adquirida ou recebida de terceiros entregue ao destinatário por conta e ordem do adquirente originário, em venda à ordem', 'Saída'),
        ('5402', 'Venda de produção do estabelecimento em operação com produto sujeito a ST, na condição de contribuinte substituto', 'Saída'),
        ('5913', 'Retorno de mercadoria ou bem recebido para demonstração ou mostruário', 'Saída'),
        ('6105', 'Venda de mercadoria adquirida ou recebida de terceiros, que não deva por ali transitar', 'Saída Interestadual'),
        ('6106', 'Venda de mercadoria adquirida ou recebida de terceiros, efetuada fora do estabelecimento', 'Saída Interestadual'),
        ('6107', 'Venda de produção do estabelecimento, destinada a não contribuinte', 'Saída Interestadual'),
        ('6115', 'Venda de mercadoria adquirida ou recebida de terceiros, recebida anteriormente em consignação mercantil', 'Saída Interestadual'),
        ('6118', 'Venda de mercadoria adquirida ou recebida de terceiros entregue ao destinatário por conta e ordem do adquirente originário, em venda à ordem', 'Saída Interestadual'),
        ('6401', 'Venda de produção do estabelecimento em operação com produto sujeito a ST, na condição de contribuinte substituto', 'Saída Interestadual'),
        ('6402', 'Venda de produção do estabelecimento em operação com produto sujeito a ST, na condição de contribuinte substituído', 'Saída Interestadual'),
        ('6655', 'Venda de combustível ou lubrificante de produção do estabelecimento destinados à comercialização', 'Saída Interestadual'),
        ('6911', 'Remessa de amostra grátis', 'Saída Interestadual'),
        ('6912', 'Remessa de mercadoria ou bem para demonstração', 'Saída Interestadual'),
        ('6913', 'Retorno de mercadoria ou bem recebido para demonstração', 'Saída Interestadual'),
        ('6916', 'Retorno de mercadoria ou bem recebido para conserto ou reparo', 'Saída Interestadual'),
        ('6923', 'Remessa de mercadoria por conta e ordem de terceiros, em venda à ordem', 'Saída Interestadual');

    SELECT CONCAT(ROW_COUNT(), ' registros base inseridos em tbDimCfop.') AS 'Status';

    -- ETAPA 4: Enriquecimento com Classificação de Negócio
    UPDATE tbDimCfop
    SET ClasseOperacao = CASE
        WHEN CodCfop = '0' THEN 'Dado Inválido'
        WHEN DescricaoCfop LIKE 'Venda de bem do ativo imobilizado' THEN 'Venda de Ativo'
        WHEN DescricaoCfop LIKE 'Venda de%' OR DescricaoCfop LIKE 'Prestação de serviço%' THEN 'Venda'
        WHEN DescricaoCfop LIKE 'Devolução de venda%' OR DescricaoCfop LIKE 'Anulação de valor relativo à venda%' THEN 'Devolução de Venda'
        WHEN DescricaoCfop LIKE 'Devolução de compra%' THEN 'Devolução de Compra'
        WHEN DescricaoCfop LIKE 'Transferência%' THEN 'Transferência'
        WHEN NaturezaCfop LIKE '%Saída%' THEN 'Outras Saídas'
        WHEN NaturezaCfop LIKE '%Entrada%' THEN 'Outras Entradas'
        ELSE 'Não Classificado'
    END;

    -- ETAPA 5: Preenchimento da flag de Receita Bruta
    UPDATE tbDimCfop
    SET GeraReceitaBruta = CASE
        WHEN ClasseOperacao IN ('Venda', 'Venda de Ativo') THEN 'Sim'
        ELSE 'Não'
    END;

    -- Sinaliza a conclusão do processo
    SELECT 'Processo de carga e enriquecimento concluído (v2.3).' AS 'Status';
    
    -- Restaura a configuração original do safe update antes de sair
    SET SQL_SAFE_UPDATES = @OLD_SQL_SAFE_UPDATES;

END