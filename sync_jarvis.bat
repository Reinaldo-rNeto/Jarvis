@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ============================================
echo   Jarvis Holograma - sincronizar com GitHub
echo ============================================
echo.

where git >nul 2>nul
if errorlevel 1 (
    echo [ERRO] Git nao foi encontrado neste PC.
    echo Instale em https://git-scm.com/download/win e rode este script de novo.
    echo.
    pause
    exit /b 1
)

if not exist ".git" (
    echo Primeira vez: iniciando repositorio git nesta pasta...
    git init
    git branch -M main
)

git remote get-url origin >nul 2>nul
if errorlevel 1 (
    echo Configurando repositorio remoto...
    git remote add origin https://github.com/Reinaldo-rNeto/Jarvis.git
)

if not exist ".gitignore" (
    echo [AVISO] .gitignore nao encontrado nesta pasta - rode de novo depois de colocar o .gitignore aqui.
)

echo.
echo Adicionando alteracoes...
git add -A

git diff --cached --quiet
if errorlevel 1 (
    set /p msg="Mensagem do commit (Enter para usar uma padrao): "
    if "!msg!"=="" set msg=sync: atualizacao de %date% %time%
    git commit -m "!msg!"
) else (
    echo Nada novo para commitar.
)

echo.
echo Enviando para o GitHub...
echo (na primeira vez pode abrir o navegador pedindo para voce fazer login - so acontece uma vez)
git push -u origin main

echo.
echo ============================================
echo   Concluido!
echo ============================================
pause
