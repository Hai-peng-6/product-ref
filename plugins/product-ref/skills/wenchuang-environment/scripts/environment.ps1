[CmdletBinding()]
param(
 [ValidateSet('Check','Fetch','Apply')][string]$Mode='Check',
 [string]$Root,
 [ValidateSet('Runtime','Design','Model','All','CorelDRAW','Adobe')][string]$Profile='All',
 [switch]$Json,[switch]$Remember,[switch]$OpenVendorSetup,[string]$PythonPath,
 [string]$SoftwareRoot
)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
if($env:OS -ne 'Windows_NT'){throw '当前适配器仅支持 Windows'}
. "$PSScriptRoot\sources.ps1"
function Resolve-InstallRoot([string]$Value){
    if($Value -notmatch '^[a-zA-Z]:[\\/]' -or $Value -match '[\x00-\x1F"<>|?*\[\]]|(^|[\\/])\.\.([\\/]|$)|[. ]([\\/]|$)' -or $Value.Substring(2).Contains(':')){throw '请选择本地绝对路径，不能用相对路径、通配符或上级跳转'}
    $p=[IO.Path]::GetFullPath($Value).TrimEnd('\')
    $drive=[IO.Path]::GetPathRoot($p)
    if($p.Length -le 3 -or !(Test-Path -LiteralPath $drive)){throw '请选择已有盘符下的独立目录'}
    if($p -eq $env:USERPROFILE -or $p -match ('^'+[regex]::Escape($env:windir)+'(\\|$)')){throw '不能使用系统目录或用户主目录'}
    if((Test-Path -LiteralPath $p) -and !(Test-Path -LiteralPath $p -PathType Container)){throw '目标不是文件夹'}
    for($q=$p;$q.Length -gt 3;$q=Split-Path -Parent $q){
        if((Test-Path -LiteralPath $q) -and ((Get-Item -LiteralPath $q -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw "路径中存在链接，请改用实际路径 $q"}
    }
    return $p
}
if($Mode -ne 'Check' -and !$Root){throw '未选择安装位置。请先询问用户，再传入 -Root。未下载或安装。'}
$locationFile=Join-Path $HOME '.product-ref\location.json'
$legacyLocationFile=Join-Path $HOME '.wenchuang-studio\location.json'
if(!$Root -and $Mode -eq 'Check'){
    $locSrc=if(Test-Path -LiteralPath $locationFile){$locationFile}elseif(Test-Path -LiteralPath $legacyLocationFile){$legacyLocationFile}else{$null}
    if($locSrc){
    $record=Get-Content -Raw -Encoding UTF8 -LiteralPath $locSrc | ConvertFrom-Json
    $Root=$record.root
    if(!$SoftwareRoot){$SoftwareRoot=$record.softwareRoot}
    }
}
if($Root){$Root=Resolve-InstallRoot $Root}
if($SoftwareRoot){$SoftwareRoot=Resolve-InstallRoot $SoftwareRoot}else{$SoftwareRoot=$Root}
if($Mode -ne 'Check' -and ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64' -or ![Environment]::Is64BitProcess)){throw '安装需要 Windows x64 和 64 位 PowerShell'}
$apps=@(Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*','HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*','HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*' -ErrorAction SilentlyContinue)
function Get-AppInfo($Name,$Exe,$Pattern,$Rel,$Extra,$Com){
    $found=@()
    if($SoftwareRoot){
        $found+=Join-Path $SoftwareRoot $Rel
        $found+=Join-Path "$SoftwareRoot\$Name" $Rel
        if($Name -eq 'Blender'){$found+=Join-Path $SoftwareRoot 'Blender\blender.exe'}
    }
    $found+=@($apps | Where-Object {$_.DisplayName -match $Pattern -and $_.InstallLocation} | Sort-Object DisplayVersion -Descending | ForEach-Object {Join-Path $_.InstallLocation.Trim('"') $Rel})
    $found+=$Extra
    foreach($reg in @('HKLM:','HKCU:')){
        $entry=Get-Item "$reg\Software\Microsoft\Windows\CurrentVersion\App Paths\$Exe" -ErrorAction SilentlyContinue
        if($entry){$found+=[string]$entry.GetValue('')}
    }
    $found+=@(Get-Command $Exe -CommandType Application -ErrorAction SilentlyContinue | ForEach-Object Source)
    $file=$null
    foreach($patternPath in $found){
        if(!$patternPath){continue}
        $file=Get-Item -Path $patternPath.Trim('"') -ErrorAction SilentlyContinue | Where-Object {$_.Name -eq $Exe -and !$_.PSIsContainer} | Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if($file){break}
    }
    $state=if($file){'detected'}elseif($apps.DisplayName -match $Pattern){'registered_only'}else{'missing'}
    [pscustomobject]@{name=$Name;state=$state;path=$file.FullName;version=$file.VersionInfo.FileVersion;com=if($Com){Test-Path "Registry::HKEY_CLASSES_ROOT\$Com"}else{$null}}
}
function Read-Probe($Exe,[switch]$Full){
    if(!$Exe -or !(Test-Path -LiteralPath $Exe -PathType Leaf)){return}
    $argList=@('-I','-B',"$PSScriptRoot\probe.py")
    if($Full){$argList+='full'}
    try{
        $data=& $Exe @argList 2>$null
        if($LASTEXITCODE -eq 0){return ($data | Select-Object -Last 1 | ConvertFrom-Json)}
    }catch{return}
}
function Find-Python {
    $list=@()
    if($PythonPath){$list+=$PythonPath}
    if($Root){$list+="$Root\Python\python.exe"}
    $list+=@(Get-Command python.exe -CommandType Application -All -ErrorAction SilentlyContinue | Where-Object Source -notlike '*\Microsoft\WindowsApps\*' | ForEach-Object Source)
    $list+=@(Get-Item 'HKCU:\Software\Python\PythonCore\*\InstallPath','HKLM:\Software\Python\PythonCore\*\InstallPath' -ErrorAction SilentlyContinue | ForEach-Object {Join-Path $_.GetValue('') 'python.exe'})
    foreach($exe in $list | Select-Object -Unique){
        $v=Read-Probe $exe
        if($v.compatible -and $v.arch -match 'AMD64|x86_64'){return $v}
    }
}
function Get-Inventory {
    $pf=$env:ProgramFiles
    $all=@(
        Get-AppInfo Blender blender.exe '^Blender(\s|$)' 'blender.exe' @("$pf\Blender Foundation\Blender *\blender.exe","$pf\Steam\steamapps\common\Blender\blender.exe") ''
        Get-AppInfo CorelDRAW CorelDRW.exe '^CorelDRAW Graphics Suite' 'Programs64\CorelDRW.exe' @("$pf\Corel\CorelDRAW Graphics Suite*\*\Programs64\CorelDRW.exe","$pf\Corel\CorelDRAW Graphics Suite*\Programs64\CorelDRW.exe") 'CorelDRAW.Application'
        Get-AppInfo Photoshop Photoshop.exe '^Adobe Photoshop ' 'Photoshop.exe' @("$pf\Adobe\Adobe Photoshop *\Photoshop.exe") 'Photoshop.Application'
        Get-AppInfo Illustrator Illustrator.exe '^Adobe Illustrator ' 'Support Files\Contents\Windows\Illustrator.exe' @("$pf\Adobe\Adobe Illustrator *\Support Files\Contents\Windows\Illustrator.exe") 'Illustrator.Application'
        Get-AppInfo PowerPoint POWERPNT.EXE '^Microsoft (Office|365)' 'root\Office16\POWERPNT.EXE' @("$pf\Microsoft Office\root\Office16\POWERPNT.EXE") 'PowerPoint.Application'
    )
    $py=Find-Python
    $envInfo=$null
    if($Root){$envInfo=Read-Probe "$Root\venv\Scripts\python.exe" -Full}
    $todo=@()
    if(!$envInfo.private -or !$envInfo.compatible -or $envInfo.pdf_test -ne 'ok'){$todo+='Runtime'}
    $need=switch($Profile){
        'All' {'Blender','CorelDRAW','Photoshop','Illustrator'}
        'Design' {'CorelDRAW','Photoshop','Illustrator'}
        'CorelDRAW' {'CorelDRAW'}
        'Adobe' {'Photoshop','Illustrator'}
        'Model' {'Blender'}
    }
    $todo+=@($all | Where-Object {$_.name -in $need -and $_.state -ne 'detected'} | ForEach-Object name)
    $disks=@(Get-PSDrive -PSProvider FileSystem | Where-Object {$_.Name.Length -eq 1} | ForEach-Object {[pscustomobject]@{drive=$_.Name;freeGB=[math]::Round($_.Free/1GB,1)}})
    [pscustomobject]@{os=[Environment]::OSVersion.VersionString;arch=$env:PROCESSOR_ARCHITECTURE;disks=$disks;profile=$Profile;root=$Root;softwareRoot=$SoftwareRoot;python=$py;runtime=$envInfo;apps=$all;pending=$todo;notes='detected 仅表示找到程序文件，许可和启动状态未核实。PowerPoint 为可选项。'}
}
function Install-Runtime($inventory,$cache){
    $py=$inventory.python
    $venv="$Root\venv"
    $runner="$venv\Scripts\python.exe"
    $existing=Read-Probe $runner
    if($existing.compatible -and $existing.private){$py=$existing}
    if(!$py){
        $installer=Get-PythonInstaller $cache
        if($Mode -eq 'Apply'){
            if(Test-Path -LiteralPath "$Root\Python"){throw 'Python 目标已存在，需核实后再安装'}
            $params='/passive InstallAllUsers=0 Include_launcher=0 Include_test=0 Include_tcltk=1 Include_pip=1 AssociateFiles=0 PrependPath=0 Shortcuts=0 TargetDir="'+$Root+'\Python"'
            $result=Start-Process -FilePath $installer -ArgumentList $params -PassThru -Wait
            if($result.ExitCode -ne 0){throw "Python 安装退出码 $($result.ExitCode)"}
            $py=Read-Probe "$Root\Python\python.exe"
            if(!$py.compatible){throw 'Python 安装后未通过 Tcl 与版本复查'}
        }
    }
    $tag=if($py){'cp'+($py.python.Split('.')[0,1] -join '')}else{'cp314'}
    $wheels=@(Get-Wheels $Root $tag)
    if($Mode -eq 'Fetch'){return '已校验 Python 运行依赖，未安装'}
    if(!(Test-Path -LiteralPath $venv)){
        & $py.executable -I -B -m venv $venv | Out-Null
        if($LASTEXITCODE -ne 0){throw '独立环境创建失败'}
    }elseif(!$existing.private -or !$existing.compatible -or [IO.Path]::GetFullPath($existing.executable) -ne $runner){
        throw '已存在的 venv 无法确认，未覆盖。请选择新目录。'
    }
    & $runner -I -B -m pip --isolated --disable-pip-version-check install --no-cache-dir --no-index --no-deps @wheels | Out-Null
    if($LASTEXITCODE -ne 0){throw '依赖安装失败'}
    & $runner -I -B -m pip --isolated --disable-pip-version-check check | Out-Null
    if($LASTEXITCODE -ne 0){throw '依赖版本冲突'}
    return '已配置独立环境'
}
function Invoke-Component($Name,$inventory,$cache){
    if($Name -eq 'Runtime'){return Install-Runtime $inventory $cache}
    $targets=if($Name -eq 'Adobe'){@('Illustrator','Photoshop')}else{@($Name)}
    if($inventory.apps | Where-Object {$_.name -in $targets -and $_.state -eq 'registered_only'}){throw '已检测到注册记录但路径不明，请先定位程序，避免重复安装。'}
    if($Name -eq 'Blender'){
        $file=Get-BlenderZip $cache
        if($Mode -eq 'Fetch'){return $file}
        $target="$SoftwareRoot\Blender"
        if(Test-Path -LiteralPath $target){throw '目标已有同名目录，请核查 Blender 位置'}
        $stage=Join-Path $SoftwareRoot ('blender-stage-'+[guid]::NewGuid().ToString('N'))
        Expand-Archive -LiteralPath $file -DestinationPath $stage
        $dirs=@(Get-ChildItem -LiteralPath $stage -Directory)
        if($dirs.Count -ne 1 -or !(Test-Path -LiteralPath (Join-Path $dirs[0].FullName 'blender.exe'))){throw '压缩包结构不符'}
        [IO.Directory]::Move($dirs[0].FullName,$target)
        return $target
    }
    $setup=Get-CommercialSetup $Name $cache
    if($Mode -eq 'Apply' -and $OpenVendorSetup){Start-Process -FilePath $setup;return "已启动向导，需确认实际安装路径及许可 $setup"}
    return "仅准备安装器，需交互完成 $setup"
}
if($Root){
    foreach($p in @("$Root\venv","$Root\venv\Scripts","$Root\Python")){Resolve-InstallRoot $p | Out-Null}
}
$initial=Get-Inventory
$log=@()
if($Mode -ne 'Check' -and $initial.pending.Count){
    $cache=Join-Path $Root 'downloads'
    foreach($p in @($cache,"$Root\wheels","$Root\venv","$Root\venv\Scripts","$Root\Python")){Resolve-InstallRoot $p | Out-Null}
    [IO.Directory]::CreateDirectory($cache) | Out-Null
    $items=@($initial.pending | ForEach-Object {if($_ -in 'Illustrator','Photoshop'){'Adobe'}else{$_}} | Select-Object -Unique)
    foreach($item in $items){
        try{$msg=Invoke-Component $item $initial $cache;$log+=[pscustomobject]@{item=$item;ok=$true;message=$msg}}
        catch{$log+=[pscustomobject]@{item=$item;ok=$false;message=$_.Exception.Message}}
    }
    $result=Get-Inventory
}else{$result=$initial}
if($Mode -eq 'Apply' -and $Remember -and $result.runtime.pdf_test -eq 'ok'){
    [IO.Directory]::CreateDirectory((Split-Path -Parent $locationFile)) | Out-Null
    [IO.File]::WriteAllText($locationFile,(@{root=$Root;softwareRoot=$SoftwareRoot}|ConvertTo-Json),[Text.UTF8Encoding]::new($false))
}
$result | Add-Member NoteProperty actions $log
$data=$result | ConvertTo-Json -Depth 9
if($Mode -ne 'Check' -and $Root -and (Test-Path -LiteralPath $Root)){
    $report=Join-Path $Root ('environment-'+(Get-Date -Format 'yyyyMMdd-HHmmss-fff')+'.json')
    [IO.File]::WriteAllText($report,$data,[Text.UTF8Encoding]::new($false))
}
if($Json){$data}else{
    $result.apps | Format-Table -AutoSize name,state,version,path | Out-Host
    $result.disks | Format-Table -AutoSize | Out-Host
    Write-Output "Python  $($result.python.executable)   版本 $($result.python.python)"
    Write-Output "独立环境  $($result.runtime.executable)   PDF 测试 $($result.runtime.pdf_test)"
    Write-Output "待处理  $($result.pending -join ', ')"
    $log | Format-List | Out-Host
    Write-Output $result.notes
}
if(@($log | Where-Object {!$_.ok}).Count){exit 1}
if($Mode -eq 'Apply' -and $result.pending.Count){exit 2}

