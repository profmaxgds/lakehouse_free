# Auditoria

Toda ação relevante vira um **evento** na trilha de auditoria. A trilha só aceita inclusões: nada é alterado ou apagado pela aplicação.

## O que é registrado

| Categoria | Exemplos |
| --- | --- |
| **acesso** | login, logout, falha de login, bloqueio, MFA, criação de token, troca de senha |
| **governança** | GRANT, REVOKE, pedidos e aprovações de acesso, filtros de linha, máscaras, usuários e grupos |
| **dados** | cada consulta SQL, célula de notebook, widget e leitura do Power BI: texto, tabelas usadas, linhas, duração; acessos negados |
| **estrutura** | criar, alterar e remover catálogos, schemas, tabelas e views |
| **conectores** | criar, alterar, executar, falhar, ajustar marca d'água, ler segredo para teste |
| **exportação** | download de CSV, exportação de auditoria e de configuração |
| **configuração** | cofres, credenciais, storage, painéis, configurações gerais, dados de exemplo |

Cada evento guarda: data e hora, usuário, grupos, IP, categoria, ação, objeto, resultado (sucesso, negado, erro) e detalhes. **Senhas, tokens e segredos nunca são gravados**: aparecem como `••••`.

## Integridade (encadeamento por hash)

Cada evento leva um "lacre": um código calculado a partir do próprio evento **e do lacre do evento anterior**. Se alguém alterar ou apagar um evento antigo direto no banco, a corrente de lacres quebra a partir dali.

O botão **Verificar integridade** recalcula toda a corrente e diz se está íntegra ou em qual evento quebrou.

## Consultar e exportar

- Filtros por categoria, usuário, ação, objeto e período. Clique num evento para ver todos os detalhes.
- **Exportar CSV** baixa o resultado filtrado (até 200 mil eventos).
- **Relatórios**: logins por usuário, acessos negados, exportações e consultas fora do horário (antes das 7h e depois das 20h), nos últimos 30 dias.

## Auditoria no Delta

De hora em hora, o orquestrador copia os eventos novos para a tabela **`system.audit.events`**. Assim é possível analisar a auditoria com SQL, notebooks e painéis como qualquer outra tabela, e ela fica guardada no lake. A retenção (Configurações → Retenção) só apaga do PostgreSQL eventos **já copiados** para o Delta.

# Configurações

| Aba | Quem vê | Para que serve |
| --- | --- | --- |
| **Minha conta** | todos | senha, MFA, tokens de acesso pessoal, sair de todos os dispositivos |
| **Aparência** | todos | tema (claro, escuro, temas de programador); o administrador define o padrão e o nome da plataforma |
| **Power BI** | quem vê painéis | conjuntos de dados e como conectar |
| **Segurança** | administradores | **verificação de segurança** e as regras de sessão, bloqueio, senha e MFA |
| **Endereço de acesso** | administradores | endereço público (https://…), hosts aceitos, forçar HTTPS, HSTS, proxies na frente |
| **Dados de exemplo** | administradores | gerar e remover o ambiente simulado |
| **Login (SSO Entra ID)** | administradores | login com a conta Microsoft |
| **Notificações** | administradores | SMTP para e-mail e webhook do Teams (alertas) |
| **Cluster** | administradores | workers, memória, linhas por resultado, desligamento de sessões ociosas |
| **Retenção** | administradores | dias de auditoria, bronze e histórico de consultas |
| **Exportar / importar** | administradores | levar a configuração de um ambiente para outro |

Cada alteração gera uma **versão**, com autor e data, no quadro **Histórico de alterações** ao lado, e pode ser revertida com um clique.

## Endereço de acesso

Por padrão a plataforma responde em `http://localhost:8080`. Para que as pessoas usem um nome como `https://lakehouse.empresa.com.br`:

1. **Aponte o nome para o servidor.** Na empresa, peça um registro DNS e um certificado HTTPS. Para testar só no seu computador, rode `./iniciar.sh endereco lakehouse.test` (Windows: `iniciar.bat endereco lakehouse.test`). O comando liga um proxy HTTPS (portas 443 e 8443), ajusta o `.env`, gera o certificado e mostra a linha para o arquivo *hosts*. No AKS, quem publica o nome é o Ingress.
2. **Informe o endereço** em **Configurações → Endereço de acesso → Endereço público** (o botão "Usar o endereço atual" preenche com o endereço da barra do navegador). Ele é usado nos links do login Microsoft, do Power BI, dos alertas e dos notebooks.
3. **Informe os proxies.** Se há um proxy na frente (Ingress, Application Gateway, o proxy do `endereco`), escolha quantos. Assim a auditoria grava o IP real de quem acessou. Sem proxy configurado, o cabeçalho `X-Forwarded-For` é ignorado, porque qualquer um poderia forjá-lo.
4. **Ligue as proteções** depois de testar:

| Proteção | O que faz |
| --- | --- |
| Aceitar só os endereços autorizados | a plataforma responde só pelo endereço público, pelos nomes da lista e pelos nomes internos (localhost e os serviços da própria plataforma). Outros nomes recebem "endereço não autorizado" (HTTP 421). Isso evita ataques que usam o cabeçalho *Host*. |
| Forçar HTTPS | quem chega por `http://` é redirecionado para o endereço `https://`. As chamadas internas entre os serviços continuam funcionando. |
| HSTS | o navegador grava que este endereço só funciona em HTTPS e passa a recusar `http://` por 1 ano. Ligue só quando o HTTPS estiver estável. |

O quadro **Como o servidor está vendo você** mostra o host, o protocolo e o IP que chegaram e ajuda a conferir a configuração. A tela avisa antes de salvar uma regra que bloquearia o endereço que você está usando.

Para voltar ao localhost: `./iniciar.sh endereco remover` e apague o endereço público na tela.

## Login com a conta Microsoft (Entra ID)

1. No **portal do Azure → Entra ID → Registros de aplicativo → Novo registro**.
2. **URI de redirecionamento** (Web): `https://<sua-plataforma>/api/auth/oidc/callback` (a tela mostra o endereço exato, montado a partir do **endereço público**).
3. Em **Certificados e segredos**, crie um **segredo do cliente** e guarde-o como credencial no cofre da plataforma (tipo `oauth2_client`, campo client secret).
4. Em **Configuração de token**, adicione a declaração **groups** se quiser sincronizar grupos.
5. Na plataforma, **Configurações → Login (SSO)**:

| Campo | Valor |
| --- | --- |
| Habilitar SSO | marcado |
| Issuer | `https://login.microsoftonline.com/<tenant-id>/v2.0` |
| Client ID | ID do aplicativo registrado |
| Client secret | a credencial criada no passo 3 |
| Perfil padrão | perfil de quem entra pela primeira vez (ex.: Analista) |
| Mapeamento de grupos | `{"<object-id-do-grupo-no-Entra>": "soc_sp"}` |

Na tela de login aparece o botão **Entrar com Microsoft**. Quem entra pela primeira vez é criado com o perfil padrão; os grupos mapeados são atualizados a cada login.

## Notificações

- **E-mail**: servidor SMTP, porta (587 com STARTTLS), usuário, senha (credencial do cofre) e remetente.
- **Teams**: crie um *Incoming Webhook* (ou fluxo do Workflows) no canal e guarde a URL como credencial; escolha-a aqui. Alertas sem destino próprio usam esse webhook.

## Exportar e importar configuração

- **Exportar** gera um JSON com configurações, cofres, credenciais (só os nomes dos segredos), storage e conectores. **Nenhuma senha sai.**
- **Importar** cria no outro ambiente as credenciais (apontando para segredos com o mesmo nome no cofre de lá) e os conectores, que chegam **desativados** para revisão.

Fluxo típico: monte e teste em desenvolvimento → exporte → importe em produção → revise URLs e ative.
