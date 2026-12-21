# Windows x64 installers. Vendor launchers remain interactive.
function Save-WebFile($Uri,$Path) {
    if($Uri -match '^https://files\.pythonhosted\.org/'){
        $ProgressPreference='SilentlyContinue'
        Invoke-WebRequest -UseBasicParsing -Uri $Uri -OutFile $Path -TimeoutSec 180 -ErrorAction Stop
        return
    }
    $curl=Join-Path $env:SystemRoot 'System32\curl.exe'
    if(!(Test-Path -LiteralPath $curl)){throw '系统缺少 curl.exe，需 Windows 10 1803 或更新系统。'}
    & $curl -q --fail --location --proto '=https' --proto-redir '=https' --silent --show-error --connect-timeout 20 --max-time 1200 --retry 1 --output $Path $Uri
    if($LASTEXITCODE -ne 0){throw "下载失败 $Uri"}
}
function Get-WebText($Uri){
    $s=& "$env:SystemRoot\System32\curl.exe" -q --fail --location --proto '=https' --proto-redir '=https' --silent --show-error --connect-timeout 20 --max-time 50 $Uri
    if($LASTEXITCODE -ne 0){throw "无法获取发布清单 $Uri"}
    return $s -join [Environment]::NewLine
}
function Test-Publisher($Path,$Pattern){
    $sig=Get-AuthenticodeSignature -LiteralPath $Path
    if($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch $Pattern){throw "签名或发布者不符，停止执行 $Path"}
}
function Assert-Hash($Path,$Digest){
    if($Digest -notmatch '^[a-fA-F0-9]{64}$' -or (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ne $Digest){throw "SHA256 校验未通过 $Path"}
}
function Get-VerifiedFile($Uri,$Path,$Digest,$Publisher){
    $target=$Path
    if(!(Test-Path -LiteralPath $target)){
        $target=$Path+'.'+[guid]::NewGuid().ToString('N')+[IO.Path]::GetExtension($Path)
        Save-WebFile $Uri $target
    }
    if($Digest){Assert-Hash $target $Digest}
    if($Publisher){Test-Publisher $target $Publisher}
    if($target -ne $Path){[IO.File]::Move($target,$Path)}
    return $Path
}
function Get-PythonInstaller($Cache){
    $base='https://www.python.org/ftp/python/'
    $versions=[regex]::Matches((Get-WebText $base),'href="(3\.14\.\d+)/"') | ForEach-Object {[version]$_.Groups[1].Value} | Sort-Object -Descending | Select-Object -First 3
    foreach($v in $versions){
        $file="python-$v-amd64.exe"
        if((Get-WebText "$base$v/").Contains($file)){
            return Get-VerifiedFile "$base$v/$file" (Join-Path $Cache $file) '' 'CN=Python Software Foundation(,|$)'
        }
    }
    throw 'python.org 未提供可验证的 3.14 x64 安装程序'
}
function Get-BlenderZip($Cache){
    $base='https://download.blender.org/release/Blender4.5/'
    $v=[regex]::Matches((Get-WebText $base),'blender-(4\.5\.\d+)-windows-x64\.zip') | ForEach-Object {[version]$_.Groups[1].Value} | Sort-Object -Descending | Select-Object -First 1
    if(!$v){throw '未找到 Blender 4.5 LTS x64 便携包'}
    $file="blender-$v-windows-x64.zip"
    $hash=[regex]::Match((Get-WebText ($base+"blender-$v.sha256")),'(?im)^([a-f0-9]{64})\s+\*?'+[regex]::Escape($file)+'\s*$').Groups[1].Value
    if(!$hash){throw '官方清单缺少 ZIP 的校验值'}
    return Get-VerifiedFile "$base$file" (Join-Path $Cache $file) $hash ''
}
function Get-CommercialSetup($Name,$Cache){
    if($Name -eq 'CorelDRAW'){
        return Get-VerifiedFile 'https://www.corel.com/akdlm/6763/downloads/free/trials/GraphicsSuite/2026/3%248Fd2xH/CDGS2026.exe' (Join-Path $Cache 'CDGS2026.exe') '' 'CN=COREL CORPORATION(,|$)'
    }
    $file=Join-Path $Cache 'CreativeCloud.exe'
    if(!(Test-Path -LiteralPath $file)){
        $winget=Get-Command winget.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if(!$winget){throw 'Adobe 下载需要 WinGet，或使用 https://helpx.adobe.com/download-install/kb/creative-cloud-desktop-app-download.html'}
        $tmp=Join-Path $Cache ([guid]::NewGuid().ToString())
        & $winget.Source download --id Adobe.CreativeCloud --exact --source winget --download-directory $tmp --disable-interactivity --skip-dependencies | Out-Null
        if($LASTEXITCODE -ne 0){throw 'WinGet 无法下载 Creative Cloud。请检查软件源，或通过 Adobe 官网获取。'}
        $files=@(Get-ChildItem -LiteralPath $tmp -Recurse -Filter '*.exe' -File)
        if($files.Count -ne 1){throw '未找到唯一的 Adobe 安装程序'}
        Test-Publisher $files[0].FullName 'CN=Adobe (Inc\.?|Systems Incorporated)(,|$)'
        [IO.File]::Move($files[0].FullName,$file)
    }
    Test-Publisher $file 'CN=Adobe (Inc\.?|Systems Incorporated)(,|$)'
    return $file
}
function Get-Wheels($Root,$Tag){
    $dir=Join-Path $Root 'wheels'
    [IO.Directory]::CreateDirectory($dir) | Out-Null
    $lines=@(Get-Content -LiteralPath "$PSScriptRoot\wheels.sha256" | Where-Object {$_ -match "-(py3-none-any|$Tag-$Tag-win_amd64)\.whl "})
    if($lines.Count -ne 5){throw "没有匹配 $Tag 的五个依赖校验值"}
    foreach($line in $lines){
        $file,$digest=$line.Split(' ')
        $pkg,$version=$file.Split('-')[0,1]
        $path=Join-Path $dir $file
        if(!(Test-Path -LiteralPath $path)){
            $meta=Invoke-RestMethod -UseBasicParsing -Uri "https://pypi.org/pypi/$pkg/$version/json" -TimeoutSec 30 -ErrorAction Stop
            $record=$meta.urls | Where-Object filename -eq $file
            if(!$record -or $record.url -notmatch '^https://files\.pythonhosted\.org/' -or $record.digests.sha256 -ne $digest){throw "PyPI 发布记录不符 $file"}
            Get-VerifiedFile $record.url $path $digest '' | Out-Null
        }
        Assert-Hash $path $digest
        $path
    }
}


