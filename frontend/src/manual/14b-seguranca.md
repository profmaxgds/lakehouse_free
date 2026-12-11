# Segurança da plataforma

Esta seção resume os requisitos de segurança que a plataforma atende, como conferi-los e o roteiro para levar a plataforma para produção.

## Verificação de segurança

**Configurações → Segurança** abre com a **verificação de segurança**: a plataforma confere a própria instalação e dá uma nota de 0 a 100.

- **Vermelho (corrigir):** risco real, como segredo padrão, senha conhecida ou trilha de auditoria quebrada.
- **Amarelo (atenção):** recomendação que ainda não foi seguida.
- **Verde:** item atendido.

Cada item diz o que foi encontrado e como corrigir; o botão **Abrir** leva direto à configuração. Com `LAKE_ENV=prod`, vários avisos passam a contar como falha. Cada verificação fica registrada na auditoria.

| Área | O que é conferido |
| --- | --- |
| Servidor | segredo das sessões (`LAKE_JWT_SECRET`) diferente do padrão e longo; chave mestra (`LAKE_MASTER_KEY`) definida; ambiente |
| Endereço | acesso por HTTPS; HTTPS forçado e HSTS; restrição de hosts |
| Login | contas com senha inicial ou de exemplo; MFA de administradores e demais usuários; quantidade de administradores; política de senha; bloqueio por tentativas; duração da sessão; contas paradas há mais de 90 dias |
| Tokens | tokens pessoais sem validade, com mais de 1 ano ou sem uso há mais de 90 dias |
| Segredos | cofre local de desenvolvimento em uso; credenciais vencendo |
| Dados | storage local em vez de ADLS; conectores sem verificação de certificado; dados de exemplo instalados |
| Auditoria | integridade da corrente de lacres; atraso da cópia para o Delta; retenção mínima de 365 dias |

## Requisitos atendidos

| Requisito | Como a plataforma atende |
| --- | --- |
| Senhas guardadas com segurança | só o *hash* bcrypt fica no banco; a senha nunca é gravada nem aparece nos logs |
| Política de senha | tamanho mínimo, maiúscula, minúscula, número, símbolo; recusa senhas comuns e com o nome de usuário; validade opcional |
| Troca no primeiro acesso | senha criada ou redefinida por um administrador precisa ser trocada pela pessoa |
| Força bruta | bloqueio da conta após N erros e limite de tentativas por endereço IP; o tempo de resposta não revela se o usuário existe |
| Segundo fator (MFA) | TOTP (Microsoft/Google Authenticator), obrigatório para administradores ou para todos; sem MFA cadastrado, a sessão só serve para cadastrá-lo |
| Sessão | token curto renovado só com uso; encerramento por inatividade; duração máxima; **Sair** invalida o token na hora; "sair de todos os dispositivos"; troca de senha, mudança de perfil, desativação e redefinição de MFA encerram as sessões da pessoa |
| Token fora da URL | a sessão vai só no cabeçalho `Authorization`; o login Microsoft devolve um código de uso único (60 s), trocado pela sessão sem passar pela URL |
| Login Microsoft (OIDC) | `state` assinado e preso ao navegador por cookie (protege contra CSRF de login), `nonce` conferido, emissor e audiência validados; usuário desativado não entra |
| Menor privilégio | perfis com capacidades separadas; GRANTs por catálogo, schema e tabela; filtros de linha; máscaras de coluna; tudo aplicado também no Power BI e nos notebooks |
| Segredos | ficam no Azure Key Vault; a plataforma guarda só o nome do segredo e nunca devolve o valor pela tela ou pela API |
| Tokens pessoais | só o *hash* fica no banco; o token aparece uma única vez e vence em no máximo 1 ano |
| Transporte | HTTPS (Ingress, proxy da empresa ou `./iniciar.sh endereco`), redirecionamento forçado e HSTS configuráveis |
| Cabeçalhos do navegador | Content-Security-Policy (só scripts da própria plataforma; a plataforma não pode ser embutida em outros sites), X-Frame-Options, X-Content-Type-Options, Referrer-Policy, Permissions-Policy, isolamento de origem (COOP/CORP) e `Cache-Control: no-store` nas respostas da API |
| Cabeçalho *Host* | restrição opcional aos endereços autorizados |
| IP real na auditoria | `X-Forwarded-For` lido só a partir dos proxies configurados e da direita para a esquerda (os valores da esquerda podem ser forjados) |
| Conectores (SSRF) | bloqueio dos serviços de metadados da nuvem (que entregariam as credenciais da identidade do pod), dos endereços link-local e da própria máquina; redes internas da empresa continuam liberadas |
| Auditoria íntegra | trilha só-append com encadeamento por hash, verificável na tela e copiada para o Delta |
| Produção à prova de descuido | com `LAKE_ENV=prod` a API **não sobe** se o segredo das sessões, a chave mestra ou a senha inicial do administrador estiverem no padrão, e a documentação interativa da API (`/api/docs`) fica desligada |
| Notebooks | o JupyterHub recebe um token de 2 minutos que a API não aceita para outras chamadas; dentro do notebook valem as permissões da pessoa |

## Roteiro para produção

1. `LAKE_ENV=prod` e segredos fortes no Key Vault: `LAKE_JWT_SECRET`, `LAKE_MASTER_KEY`, `LAKE_ADMIN_PASSWORD` e a senha do PostgreSQL.
2. Publicar com HTTPS e informar o endereço público; marcar os proxies; ligar a restrição de hosts, o HTTPS forçado e o HSTS.
3. Ligar o login Microsoft (SSO) e exigir MFA dos administradores locais.
4. Trocar a senha do administrador inicial e não usar os dados de exemplo.
5. Usar o Azure Key Vault para os segredos e o ADLS Gen2 para as tabelas, com *soft delete*.
6. Rodar a **verificação de segurança** e zerar os itens vermelhos.
7. Revisar uma vez por mês: contas paradas, tokens sem uso, credenciais vencendo e o relatório de acessos negados da auditoria.
