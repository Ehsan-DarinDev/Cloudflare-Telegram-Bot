param([Parameter(Mandatory=$true)][string]$Server, [int]$Port = 22, [string]$Key)
$ErrorActionPreference = 'Stop'
$options = @('-o','StrictHostKeyChecking=yes')
if ($Key) { $options += @('-i',$Key) }
$folder = ssh @options -p $Port $Server 'mktemp -d /tmp/cftelegram.XXXXXXXX'
if ($LASTEXITCODE -ne 0 -or $folder -notmatch '^/tmp/cftelegram\.[a-zA-Z0-9]{8}$') { throw 'SSH failed' }
Push-Location $PSScriptRoot
try {
    scp @options -P $Port bot.py manage.py install.sh VERSION test_bot.py README.md "${Server}:$folder/"
    if ($LASTEXITCODE -ne 0) { throw 'Upload failed' }
    ssh @options -t -p $Port $Server "cd $folder && if [ 0 = `$(id -u) ]; then sh install.sh && /usr/local/sbin/cfbot; else sudo sh install.sh && sudo /usr/local/sbin/cfbot; fi"
    if ($LASTEXITCODE -ne 0) { throw 'Remote setup failed' }
} finally {
    Pop-Location
}
