$ErrorActionPreference = 'Stop'
$modelDir = Join-Path $env:LOCALAPPDATA 'GraphScholar'
New-Item -ItemType Directory -Force -Path $modelDir | Out-Null

function Get-VerifiedFile($Name, $Url, $Hash) {
    $target = Join-Path $modelDir $Name
    if (!(Test-Path -LiteralPath $target)) {
        curl.exe -fSL --retry 2 $Url -o $target
        if ($LASTEXITCODE) { throw "Download failed for $Name" }
    }
    if ((Get-FileHash -LiteralPath $target).Hash -ne $Hash) {
        throw "Checksum mismatch for $Name. Check the local file before retrying."
    }
}

Get-VerifiedFile 'llama.zip' 'https://github.com/ggml-org/llama.cpp/releases/download/b6500/llama-b6500-bin-win-cpu-x64.zip' '73E00267E852E666A6FCE2C3FB7A2603DD1934A37259F3F45C2C1B6983FA605A'
Get-VerifiedFile 'qwen.gguf' 'https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf' '74A4DA8C9FDBCD15BD1F6D01D621410D31C6FC00986F5EB687824E7B93D7A9DB'
if (!(Test-Path "$modelDir/llama/llama-server.exe")) {
    Expand-Archive "$modelDir/llama.zip" "$modelDir/llama"
}
& "$modelDir/llama/llama-server.exe" -m "$modelDir/qwen.gguf" --host 127.0.0.1 --port 8091 -c 4096 -t 2 -np 1 --alias graphscholar --no-webui
