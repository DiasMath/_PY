SELECT 
    DISTINCT NumeroNota
FROM
    LOJAJUNTOS_DW.tbFatoMovimentacoesFiscaisItens
WHERE 1=1
AND TipoOperacao = "Saída"
AND SituacaoNota IN ("Autorizada", "Emitida DANFE")
AND IdTempoEmissao LIKE "2026%"
AND IdNaturezaOperacao = 22
AND IdCategoriaFinanceira = 0


#CALL `LOJAJUNTOS_DW`.`spCarga_FatoMovimentacoesFiscais`("2026-03-03", "2026-03-03");
#CALL `LOJAJUNTOS_DW`.`spCarga_FatoMovimentacoesFiscaisItens`("2026-03-03", "2026-03-03");
