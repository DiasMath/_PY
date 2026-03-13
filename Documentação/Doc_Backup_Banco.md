# 🛡️ Documentação de Teste e Restauração de Backups (MySQL)

Este documento detalha os procedimentos oficiais para testar a integridade dos backups em um ambiente isolado (Docker) e as instruções de emergência para restaurar o banco de dados em produção.

Nossos backups são gerados no formato "Full Dump" e contêm as flags `--add-drop-database` e `--databases`. Isso significa que **o script recriará o banco de dados do zero**, apagando a versão anterior (se existir) antes de inserir os dados limpos.

---

## 🧪 PARTE 1: Como Testar o Backup em Ambiente Isolado (Docker)

Testar o backup localmente garante que os arquivos gerados estão íntegros e que o portal web funcionará perfeitamente em caso de desastre, sem afetar o ambiente de produção.

### Passo 1: Iniciar o Container de Teste
Para evitar conflitos com o banco de dados principal rodando na máquina na porta padrão (3306), subiremos o container do MySQL mapeando para a porta **3307**.

Abra o terminal (PowerShell) e execute:
```powershell
docker run --name mysql-homologacao -e MYSQL_ROOT_PASSWORD=senha_teste -p 3307:3306 -d mysql:latest
(Aguarde cerca de 15 segundos para que o MySQL inicialize completamente).
```
Passo 2: Transferir o Arquivo de Backup
Como o PowerShell do Windows não suporta o operador de injeção direta (<) de forma nativa sem quebrar a codificação de caracteres (como acentos e emojis), o método mais seguro é copiar o arquivo para dentro do container.

PowerShell
# Substitua o caminho abaixo pelo caminho real do seu arquivo .sql
docker cp "D:\Caminho\Para\Seu\Backup\SEU_ARQUIVO.sql" mysql-homologacao:/tmp/backup.sql
Passo 3: Executar a Restauração
Com o arquivo dentro do container, mande o MySQL processá-lo nativamente:

PowerShell
docker exec -i mysql-homologacao mysql -u root -psenha_teste -e "source /tmp/backup.sql"
Passo 4: Validação Integrada com o Portal
A prova real de que o backup funciona é testá-lo em conjunto com o sistema.

No arquivo .env da aplicação local, altere temporariamente os dados de conexão:

DB_PORT=3307

DB_PASS=senha_teste

Inicie o portal web.

Validação de Permissões: Faça login com contas de nível master_admin e admin para validar se o controle de permissões e as restrições de acesso foram preservados corretamente.

Validação de Sessão: Deixe uma sessão inativa aberta para confirmar se a rotina automática de logout após 8 horas continua disparando conforme o esperado com os dados recém-restaurados.

Passo 5: Limpeza do Ambiente
Após homologar que tudo está funcionando perfeitamente, destrua o ambiente de teste para liberar recursos da máquina:

PowerShell
docker stop mysql-homologacao
docker rm mysql-homologacao
🚨 PARTE 2: Restauração em Produção (Procedimento de Emergência)
⚠️ ATENÇÃO: A execução deste procedimento em produção APAGARÁ o banco de dados atual e o substituirá inteiramente pela versão do backup. Certifique-se de que está usando o arquivo correto.

Cenário A: Acesso via Linha de Comando no Servidor (Linux/Bash)
Se houver acesso SSH direto ao servidor de produção:

Transfira o arquivo .sql validado para o servidor.

Execute o comando de injeção padrão:

Bash
mysql -u SEU_USUARIO_PROD -p < /caminho/no/servidor/backup_validado.sql
Cenário B: Acesso Remoto pelo Windows (PowerShell)
Se for realizar a restauração remotamente a partir de uma máquina Windows:

Abra o PowerShell.

Use o terminal forçando o motor do cmd para permitir a injeção limpa do arquivo:

PowerShell
cmd /c 'mysql -h IP_DO_SERVIDOR_PRODUCAO -u SEU_USUARIO_PROD -p < "C:\Caminho\Para\O\backup_validado.sql"'
Cenário C: Usando Interface Gráfica (DBeaver, MySQL Workbench)
Se preferir utilizar ferramentas visuais:

MySQL Workbench: Vá em Server > Data Import, selecione a opção Import from Self-Contained File, aponte para o .sql e clique em Start Import.

DBeaver: Clique com o botão direito na conexão do servidor > Ferramentas (Tools) > Restaurar Banco de Dados (Restore Database), selecione o arquivo e inicie a execução.