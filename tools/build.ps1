$ErrorActionPreference = 'Stop'
$compilerBin = 'C:\Program Files\SDCC\bin'
$root = Split-Path -Parent $PSScriptRoot
$env:PATH = $compilerBin + ';' + $env:PATH
$env:COMPILER_PATH = $compilerBin
Push-Location $root
try {
    & "$compilerBin\sdcc.exe" -Ifirmware -mstm8 --std-sdcc11 --opt-code-size --iram-size 1024 --code-loc 0x8000 --code-size 8192 --out-fmt-ihx -o heater.ihx firmware\main.c
    if ($LASTEXITCODE -ne 0) { throw 'SDCC compilation failed' }
    & "$compilerBin\makebin.exe" -s 65536 -p -o 32768 heater.ihx heater.bin
    if ($LASTEXITCODE -ne 0) { throw 'Binary conversion failed' }
    & "$compilerBin\sdcc.exe" -Ifirmware -mstm8 --std-sdcc11 --opt-code-size --iram-size 1024 --code-loc 0x8000 --code-size 8192 --out-fmt-ihx -o control_test.ihx tests\control_test.c
    if ($LASTEXITCODE -ne 0) { throw 'Controller test compilation failed' }
    Write-Host 'Built heater.ihx, heater.bin and control_test.ihx. Nothing was flashed.'
} finally {
    Pop-Location
}
