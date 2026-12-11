@echo off
REM Lakehouse - iniciar no Windows (Docker Desktop com WSL 2)
REM Uso: iniciar.bat [iniciar^|parar^|reiniciar^|status^|logs [servico]^|atualizar^|resetar^|endereco nome]
setlocal EnableExtensions
cd /d "%~dp0"
chcp 65001 >nul
set "URL=http://localhost:8080"
set "CMD=%~1"
if "%CMD%"=="" set "CMD=iniciar"

where docker >nul 2>nul
if errorlevel 1 (
  echo [X] Docker nao encontrado. Instale o Docker Desktop: https://www.docker.com/products/docker-desktop/
  pause & exit /b 1
)
docker info >nul 2>nul
if errorlevel 1 (
  echo [X] O Docker Desktop nao esta rodando. Abra o Docker Desktop, espere ficar verde e rode de novo.
  pause & exit /b 1
)
docker compose version >nul 2>nul
if errorlevel 1 (
  echo [X] "docker compose" nao encontrado. Atualize o Docker Desktop.
  pause & exit /b 1
)

if /i "%CMD%"=="iniciar"   goto iniciar
if /i "%CMD%"=="start"     goto iniciar
if /i "%CMD%"=="parar"     goto parar
if /i "%CMD%"=="stop"      goto parar
if /i "%CMD%"=="reiniciar" goto reiniciar
if /i "%CMD%"=="status"    goto status
if /i "%CMD%"=="logs"      goto logs
if /i "%CMD%"=="atualizar" goto atualizar
if /i "%CMD%"=="resetar"   goto resetar
if /i "%CMD%"=="endereco"  goto endereco
echo Uso: iniciar.bat [iniciar^|parar^|reiniciar^|status^|logs [servico]^|atualizar^|resetar^|endereco nome]
exit /b 1

:preparar
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\gerar-env.ps1"
if errorlevel 1 ( echo [X] Falha ao gerar o .env & pause & exit /b 1 )
exit /b 0

:esperar
echo ^> Aguardando a plataforma em %URL% (o primeiro build pode levar de 10 a 20 minutos)...
set /a T=0
:loop_esperar
curl -fs %URL%/api/health >nul 2>nul
if not errorlevel 1 goto pronto
set /a T+=5
if %T% GEQ 1500 ( echo. & echo [X] A plataforma nao respondeu. Veja: iniciar.bat logs api frontend & exit /b 1 )
<nul set /p "=."
timeout /t 5 /nobreak >nul
goto loop_esperar
:pronto
echo.
echo ^> Aguardando os notebooks (JupyterHub) em http://localhost:8000...
set /a T=0
:loop_hub
curl -fs http://localhost:8000/hub/health >nul 2>nul
if not errorlevel 1 goto hub_ok
set /a T+=3
if %T% GEQ 180 ( echo. & echo [!] O JupyterHub nao respondeu: os notebooks nao vao abrir. Veja: iniciar.bat logs jupyterhub & exit /b 0 )
<nul set /p "=."
timeout /t 3 /nobreak >nul
goto loop_hub
:hub_ok
echo.
exit /b 0

:iniciar
call :preparar || exit /b 1
echo ^> Construindo e subindo os servicos...
docker compose up -d --build --remove-orphans
if errorlevel 1 ( echo [X] Falha ao subir os servicos & pause & exit /b 1 )
call :esperar || ( pause & exit /b 1 )
echo.
echo Lakehouse no ar
echo   Plataforma  %URL%   (usuario admin, senha do .env - padrao Admin@12345)
echo   Dagster     http://localhost:3000
echo   Spark UI    http://localhost:8081
echo   Dica: Configuracoes ^> Dados de exemplo gera um ambiente simulado completo.
start "" %URL%
exit /b 0

:parar
docker compose down
echo ^> Servicos parados (os dados continuam nos volumes).
exit /b 0

:reiniciar
docker compose restart
call :esperar
start "" %URL%
exit /b 0

:status
docker compose ps
exit /b 0

:logs
docker compose logs -f --tail=200 %2
exit /b 0

:atualizar
call :preparar || exit /b 1
docker compose up -d --build --remove-orphans
call :esperar
echo ^> Atualizado.
exit /b 0

:endereco
call :preparar || exit /b 1
set "NOME=%~2"
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\endereco.ps1" "%NOME%" > "%TEMP%\lake-endereco.txt"
set "RC=%ERRORLEVEL%"
type "%TEMP%\lake-endereco.txt"
if "%RC%"=="2" exit /b 1
if not "%RC%"=="0" ( pause & exit /b 1 )
findstr /b "REMOVER" "%TEMP%\lake-endereco.txt" >nul
if not errorlevel 1 (
  docker compose --profile https stop proxy >nul 2>nul
  docker compose --profile https rm -f proxy >nul 2>nul
  docker compose up -d --remove-orphans
  call :esperar
  echo ^> Endereco voltou para http://localhost:8080.
  echo ! Se voce informou um endereco em Configuracoes ^> Endereco de acesso, apague-o la tambem.
  exit /b 0
)
for /f "tokens=2" %%N in ('findstr /b "OK" "%TEMP%\lake-endereco.txt"') do set "NOME=%%N"
echo ^> Subindo o proxy HTTPS para https://%NOME% ...
docker compose up -d --remove-orphans
call :esperar
findstr /i /c:" %NOME%" "%SystemRoot%\System32\drivers\etc\hosts" >nul
if errorlevel 1 (
  echo.
  echo ! O nome ainda nao aponta para este computador. Abra o Bloco de Notas COMO ADMINISTRADOR,
  echo   abra C:\Windows\System32\drivers\etc\hosts e acrescente a linha:
  echo       127.0.0.1 %NOME%
)
timeout /t 3 /nobreak >nul
docker compose cp proxy:/data/caddy/pki/authorities/local/root.crt lakehouse-ca.crt >nul 2>nul
if exist lakehouse-ca.crt (
  echo.
  echo ^> Certificado da autoridade local salvo em lakehouse-ca.crt. Para o navegador confiar, rode como administrador:
  echo       certutil -addstore -f Root lakehouse-ca.crt
  echo   ^(sem isso o navegador mostra um aviso de certificado; da para continuar mesmo assim em testes^)
)
echo.
echo Pronto: https://%NOME%   (notebooks em https://%NOME%:8443)
echo   Outras maquinas da rede: apontem %NOME% para o IP deste computador (DNS ou arquivo hosts).
echo   Depois, em Configuracoes ^> Endereco de acesso, ligue as protecoes.
start "" https://%NOME%
exit /b 0

:resetar
set /p "OK=Isso APAGA banco, tabelas e notebooks locais. Digite APAGAR para confirmar: "
if not "%OK%"=="APAGAR" ( echo Cancelado. & exit /b 1 )
docker compose down -v
echo ^> Ambiente zerado. Rode iniciar.bat para comecar de novo.
exit /b 0
