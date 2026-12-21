param([Parameter(Mandatory)][string]$Root)
$ErrorActionPreference='Stop'
$scripts=Join-Path $PSScriptRoot '..\plugins\product-ref\skills\wenchuang-environment\scripts'
$main=Join-Path $scripts 'environment.ps1'
$ps=(Get-Process -Id $PID).Path
. "$scripts\sources.ps1"
function Assert-Result($value,$msg){if(!$value){throw $msg}}
foreach($bad in @(@('-Mode','Apply'),@('-Mode','Fetch','-Root','..\ambiguous'),@('-Mode','Apply','-Root','C:\'))){
    $prev=$ErrorActionPreference
    $ErrorActionPreference='Continue'
    $null=& $ps -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $main @bad 2>&1
    $code=$LASTEXITCODE
    $ErrorActionPreference=$prev
    Assert-Result ($code -ne 0) 'accepted unsafe or missing location'
}
$probe=(& $ps -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $main -Mode Check -Root $Root -Json | ConvertFrom-Json)
Assert-Result ($probe.runtime.pdf_test -eq 'ok' -and $probe.runtime.private) 'PDF test failed'
$recheck=(& $ps -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $main -Mode Apply -Root $Root -Profile Runtime -Json | ConvertFrom-Json)
Assert-Result ($recheck.actions.Count -eq 0 -and $recheck.pending.Count -eq 0) 'repeat changed environment'
$badHash=$false
try{Assert-Hash "$scripts\requirements.txt" ('0'*64)}catch{$badHash=$_.Exception.Message -match 'SHA256'}
Assert-Result $badHash 'accepted wrong hash'
$tag='cp'+($probe.runtime.python.Split('.')[0,1] -join '')
$wheels=@(Get-Wheels $Root $tag)
Assert-Result ($wheels.Count -eq 5) 'wheel inventory'
foreach($tag in 'cp311','cp312','cp313','cp314'){
    $available=@(Get-Content "$scripts\wheels.sha256" | Where-Object {$_ -match "-(py3-none-any|$Tag-$Tag-win_amd64)\.whl [0-9a-f]{64}$"})
    Assert-Result ($available.Count -eq 5) "hash table $tag"
}
function Get-WebText($uri){
    if($uri.EndsWith('sha256')){return (('a'*64)+'  blender-4.5.11-windows-x64.zip')}
    if($uri.Contains('Blender')){return 'blender-4.5.9-windows-x64.zip blender-4.5.11-windows-x64.zip'}
    if($uri.EndsWith('python/')){return 'href="3.14.8/" href="3.14.10/"'}
    return 'python-3.14.10-amd64.exe'
}
function Get-VerifiedFile($uri,$path,$digest,$publisher){return $uri}
Assert-Result ((Get-BlenderZip $Root).EndsWith('/blender-4.5.11-windows-x64.zip')) 'blender version'
Assert-Result ((Get-PythonInstaller $Root).EndsWith('/3.14.10/python-3.14.10-amd64.exe')) 'python version'
'PASS: location guard, runtime, PDF round trip, repeat, integrity, cache, source selection (fixtures)'

