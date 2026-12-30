# Offline Tutor: installation in one command (Windows 10/11).
#
#   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/Alim391/Offline-Language-Tutor/main/install.ps1 | iex"; if ($?) { exit }
#
# The window closes at the end if everything went well; leave out the last part to keep it open.
# Running it again updates the program and keeps your lessons, models and voices.
# Options (environment variables, set before running):
#   $env:TUTOR_HOME   where to install (default: %LOCALAPPDATA%\OfflineTutor)
#   $env:TUTOR_MODEL  which model to use (default: chosen by the computer's memory)
#   $env:TUTOR_BRANCH which branch of the repository to install

function Install-OfflineTutor {
    $ErrorActionPreference = "Stop"
    $ProgressPreference = "SilentlyContinue"   # makes Invoke-WebRequest much faster
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $env:PYTHONUTF8 = "1"
    $env:PYTHONIOENCODING = "utf-8"

    $Repo = "Alim391/Offline-Language-Tutor"
    $Branch = if ($env:TUTOR_BRANCH) { $env:TUTOR_BRANCH } else { "main" }
    $InstallDir = if ($env:TUTOR_HOME) { $env:TUTOR_HOME } else { Join-Path $env:LOCALAPPDATA "OfflineTutor" }
    $PythonVersion = "3.12"

    function Step($text) { Write-Host ""; Write-Host $text -ForegroundColor Cyan }
    function Info($text) { Write-Host "  $text" }
    function Refresh-Path {
        $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
        $user = [Environment]::GetEnvironmentVariable("Path", "User")
        $env:Path = "$env:USERPROFILE\.local\bin;$env:LOCALAPPDATA\Programs\Ollama;$user;$machine"
    }

    Write-Host "Offline Tutor: установка в $InstallDir"
    Write-Host "Понадобится интернет и около 10 ГБ места. После установки интернет не нужен."

    # ---- 1. uv: installs Python and the packages ------------------------------------
    Step "1/6 Менеджер пакетов uv"
    Refresh-Path
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        Info "Уже установлен."
    } else {
        powershell -NoProfile -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
        Refresh-Path
        if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw "Не удалось установить uv." }
    }

    # ---- 2. the program itself -------------------------------------------------------
    Step "2/6 Программа"
    $tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("offline-tutor-" + [guid]::NewGuid())
    New-Item -ItemType Directory -Path $tmp | Out-Null
    try {
        $zip = Join-Path $tmp "tutor.zip"
        Invoke-WebRequest -Uri "https://github.com/$Repo/archive/refs/heads/$Branch.zip" -OutFile $zip -UseBasicParsing
        Expand-Archive -Path $zip -DestinationPath $tmp -Force
        $src = Get-ChildItem -Path $tmp -Directory | Select-Object -First 1
        New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
        # Lessons (data\), models\ and settings.local.json are not in the archive, so they are kept.
        Copy-Item -Path (Join-Path $src.FullName "*") -Destination $InstallDir -Recurse -Force
    } finally {
        Remove-Item -Path $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
    Set-Location $InstallDir
    Info "Готово."

    # ---- 3. Python and the packages --------------------------------------------------
    Step "3/6 Python и библиотеки"
    $py = Join-Path $InstallDir ".venv\Scripts\python.exe"
    $pyw = Join-Path $InstallDir ".venv\Scripts\pythonw.exe"
    if (-not (Test-Path $py)) {
        uv venv --python $PythonVersion (Join-Path $InstallDir ".venv")
        if ($LASTEXITCODE -ne 0) { throw "Не удалось создать окружение Python." }
    }
    uv pip install --python $py -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "Не удалось установить библиотеки." }

    # ---- 4. Ollama: runs the language model -----------------------------------------
    Step "4/6 Ollama"
    if ((Get-Command ollama -ErrorAction SilentlyContinue) -or (Test-Path "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe")) {
        Info "Уже установлена."
    } else {
        Info "Устанавливаю Ollama…"
        powershell -NoProfile -ExecutionPolicy ByPass -c "irm https://ollama.com/install.ps1 | iex"
        Refresh-Path
        if (-not (Test-Path "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe") -and -not (Get-Command ollama -ErrorAction SilentlyContinue)) {
            throw "Не удалось установить Ollama. Скачайте её с https://ollama.com и запустите установщик снова."
        }
    }

    # ---- 5. models and voices --------------------------------------------------------
    Step "5/6 Модель, голоса и распознавание речи"
    $assetArgs = @("-m", "app.setup_assets")
    if ($env:TUTOR_MODEL) { $assetArgs += @("--model", $env:TUTOR_MODEL) }
    & $py @assetArgs
    if ($LASTEXITCODE -ne 0) {
        $global:TutorNeedsAttention = $true
        Info "Не всё скачалось. Запустите установщик ещё раз, уже скачанное повторно не загружается."
    }

    # ---- 6. shortcuts ----------------------------------------------------------------
    Step "6/6 Ярлыки"
    New-Item -ItemType Directory -Path (Join-Path $InstallDir "data") -Force | Out-Null
    & $py -m app.shortcut
    if ($LASTEXITCODE -eq 0) {
        Info "Ярлык Offline Tutor на рабочем столе и в меню Пуск."
    } else {
        $global:TutorNeedsAttention = $true
        Info "Ярлык создать не удалось. Он появится при следующем запуске приложения."
    }

    Step "Готово!"
    Info "Открыть: ярлык Offline Tutor на рабочем столе."
    Info "Сейчас открою приложение в браузере…"
    Start-Process -FilePath $pyw -ArgumentList "-m app.launcher" -WorkingDirectory $InstallDir
}

$global:TutorNeedsAttention = $false
try {
    Install-OfflineTutor
} catch {
    $global:TutorNeedsAttention = $true
    Write-Host ""
    Write-Host "Ошибка: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Запустите установщик ещё раз. Если ошибка повторится, сообщите о ней на GitHub."
}
# Started as in the command above: the exit code tells the window whether it may close.
# (Never exit when the script was pasted into an open window: that would hide the messages.)
if ($global:TutorNeedsAttention -and ([Environment]::GetCommandLineArgs() -join " ") -match "install\.ps1") { exit 1 }
