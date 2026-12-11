# Login, senha, MFA e tokens

## Formas de entrar

| Forma | Como funciona | Quando usar |
| --- | --- | --- |
| **Usuário local** | usuário e senha cadastrados na plataforma | administração, ambientes sem SSO |
| **SSO Microsoft (Entra ID)** | botão "Entrar com Microsoft" na tela de login | uso diário na empresa: usa a mesma conta e o MFA corporativos |
| **Token de acesso pessoal** | uma chave longa começando com `lkp_` | Power BI, Excel, scripts e integrações |

## Regras de segurança do login

Todos os valores abaixo são ajustáveis em **Configurações → Segurança**.

| Regra | Padrão | O que acontece |
| --- | --- | --- |
| Senha forte | 12 caracteres, maiúscula, minúscula, número e símbolo | senhas muito comuns ou com o nome de usuário são recusadas |
| Bloqueio da conta | 5 senhas erradas | a conta fica bloqueada por 15 minutos; um administrador pode desbloquear em Acessos → Usuários |
| Limite por endereço | 30 tentativas erradas em 10 minutos | o endereço IP espera alguns minutos antes de tentar de novo, mesmo trocando de usuário |
| Inatividade | 30 minutos sem uso | a sessão é encerrada e a tela de login volta com o aviso "Sessão encerrada por inatividade" |
| Duração máxima | 12 horas | mesmo em uso, depois desse tempo é preciso entrar de novo |
| Senha do administrador | troca obrigatória | quem recebe uma senha criada ou redefinida por um administrador escolhe uma nova no primeiro acesso |
| Validade da senha | não vence | se o administrador definir dias, a troca é pedida quando a senha vencer |
| MFA obrigatório | desligado | ligado, quem ainda não tem MFA cadastra antes de usar a plataforma |

Enquanto a troca de senha ou o cadastro do MFA estão pendentes, a sessão só serve para isso: as outras telas e a API ficam bloqueadas.

Todo login, logout, falha, bloqueio e troca de senha fica na **Auditoria**.

## Trocar a senha

**Configurações → Minha conta → Senha**: informe a senha atual e a nova. A troca **encerra as sessões abertas em outros navegadores**; a sua continua. Quem entra por SSO troca a senha no próprio Microsoft.

## Sair de todos os dispositivos

Esqueceu a plataforma aberta em outro computador? **Configurações → Minha conta → Sair de todos os dispositivos** encerra todas as suas sessões, inclusive a atual. O botão **Sair** do menu encerra só a sessão deste navegador, e ela deixa de valer na hora (não fica esperando expirar).

## Ativar o MFA (autenticação em dois fatores)

1. **Configurações → Minha conta → Configurar MFA**.
2. Abra o Microsoft Authenticator, Google Authenticator ou similar e adicione uma conta pela **chave** mostrada (ou pelo link `otpauth://`).
3. Digite o código de 6 dígitos que o aplicativo mostrar e clique em **Ativar**.
4. A partir daí, o login pede o código depois da senha.

Perdeu o celular ou trocou de aparelho? Um administrador clica em **Reiniciar MFA** no seu usuário (Acessos → Usuários) e você cadastra de novo. Por segurança, você não consegue trocar o MFA sozinho depois de ativado: assim, quem roubar uma sessão aberta não consegue trocar o seu segundo fator.

## Tokens de acesso pessoal

O token é uma "senha de aplicativo": serve para ferramentas que não fazem o login pela tela (Power BI, Excel, scripts).

- Crie em **Configurações → Minha conta → Gerar token** (validade de 90 dias) ou em **Configurações → Power BI → Gerar token** (180 dias). Todo token vence em no máximo 1 ano.
- O token **aparece uma única vez**. Copie e guarde num lugar seguro.
- O token tem **as mesmas permissões que você**. Se você perder um acesso, o token perde junto.
- Para cortar o acesso, clique em **Revogar**. Sua senha continua a mesma.
- Em scripts, envie no cabeçalho: `Authorization: Bearer lkp_...`.

> Nunca use sua senha em ferramentas externas. Use sempre um token: dá para revogar a qualquer momento sem trocar a senha.


## Aparência: temas e menu

Em **Configurações → Aparência** cada pessoa escolhe o seu tema. A escolha vale em qualquer computador e muda também o editor SQL, os gráficos dos painéis e a tela de login deste navegador.

| Grupo | Temas |
| --- | --- |
| Plataforma | **Azul claro** (padrão, igual ao Painel de Vulnerabilidades), **Azul com menu escuro**, **Azul escuro**, **Verde** (versão anterior) |
| Populares entre programadores | **Dracula**, **Monokai**, **One Dark**, **Nord**, **Solarized escuro**, **Solarized claro**, **GitHub escuro** |
| Acessibilidade | **Alto contraste** |
| Automático | segue o claro/escuro do sistema operacional e troca sozinho quando o sistema troca |

O administrador define, na mesma tela, o **tema padrão** (de quem ainda não escolheu, inclusive na tela de login) e o **nome** exibido no menu e no login.

Os notebooks (JupyterLab) têm tema próprio: dentro do notebook, **Settings → Theme**.
