# Primeiros passos

## Entrar pela primeira vez

1. Abra a plataforma no navegador (no computador local: `http://localhost:8080`).
2. Entre com o administrador criado na instalação: usuário **admin**, senha **Admin@12345** (ou a definida no arquivo `.env`).
3. Vá em **Configurações → Minha conta** e **troque a senha**.
4. Ainda em Minha conta, ative o **MFA** (autenticação em dois fatores).

## Quer só conhecer a plataforma? Gere os dados de exemplo

Em **Configurações → Dados de exemplo**, clique em **Gerar dados de exemplo**. Em menos de um minuto você terá uma empresa fictícia completa:
conectores, tabelas bronze, silver e gold, painéis, usuários com permissões diferentes e conjuntos para o Power BI.
Veja a seção **Dados de exemplo** para saber o que é criado e como os indicadores são calculados.

## Roteiro do administrador para um ambiente real

Siga nesta ordem. Cada passo tem uma seção própria no manual.

| # | Onde | O que fazer |
| --- | --- | --- |
| 1 | Storage | Cadastrar a conta do ADLS Gen2 e clicar em **Testar gravação**. |
| 2 | Cofres e credenciais → Cofres | Conectar o Azure Key Vault e clicar em **Testar conexão**. |
| 3 | Cofres e credenciais → Credenciais | Criar uma credencial para cada ferramenta (Tanium, Qualys, CrowdStrike…). |
| 4 | Acessos → Grupos | Criar os grupos (ex.: `engenharia_dados`, `soc_sp`, `gestores`). |
| 5 | Acessos → Usuários | Criar os usuários, escolher o perfil, os grupos e os atributos (ex.: unidade). |
| 6 | Catálogo | Criar o catálogo (ex.: `seguranca`) com o grupo dono. |
| 7 | Conectores de API | Criar um conector a partir do modelo, **Testar conexão**, definir destino e agenda, salvar e **Executar**. |
| 8 | Editor SQL ou Notebooks | Montar as tabelas silver e gold a partir do bronze. |
| 9 | Catálogo → Acessos | Conceder leitura das tabelas gold aos grupos de analistas. |
| 10 | Painéis | Criar métricas e painéis; compartilhar com os grupos. |
| 11 | Configurações → Power BI | Publicar conjuntos de dados para quem usa Power BI. |
| 12 | Configurações → Login (SSO) | (Opcional) Ligar o login com a conta Microsoft da empresa. |

## Atalhos úteis

| Atalho | Onde | O que faz |
| --- | --- | --- |
| **Ctrl + Enter** (Windows) / **⌘ + Enter** (Mac) | Editor SQL, editores de widget | executa o SQL (ou só o trecho selecionado) |
| **Esc** | qualquer janela | fecha a janela |
| **Ctrl + Espaço** | editores de SQL | mostra sugestões de tabelas e colunas |
