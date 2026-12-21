[CmdletBinding()]
param(
    [string]$Root,
    [string]$SoftwareRoot,
    [string]$DeployRoot,
    [switch]$Codex,
    [switch]$Antigravity,
    [string]$AntigravityPluginDir,
    [switch]$TestAll,
    [switch]$Upgrade,
    [switch]$Preview,
    [string]$Rollback,
    [switch]$Uninstall,
    [string]$PhotoshopRoot,
    [string]$IllustratorRoot,
    [string]$CorelDRAWRoot
)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)

function Assert-NoReparse([string]$PathToCheck,[string]$Message){
    if((Test-Path -LiteralPath $PathToCheck) -and ((Get-Item -LiteralPath $PathToCheck -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){
        throw $Message
    }
}

function Get-ManifestVersionCheck {
    $pluginRoot=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
    $p1=Join-Path $pluginRoot 'plugin.json'
    $p2=Join-Path $pluginRoot '.codex-plugin\plugin.json'
    $p3=Join-Path $PSScriptRoot 'server.py'
    $v1=(Get-Content -LiteralPath $p1 -Raw -Encoding UTF8 | ConvertFrom-Json).version
    $v2=(Get-Content -LiteralPath $p2 -Raw -Encoding UTF8 | ConvertFrom-Json).version
    $srvText=Get-Content -LiteralPath $p3 -Raw -Encoding UTF8
    $m=[regex]::Match($srvText,"(?m)^VERSION\s*=\s*['""]([^'""]+)['""]")
    $v3=if($m.Success){$m.Groups[1].Value}else{''}
    if(!$v1 -or !$v2 -or !$v3 -or $v1 -ne $v2 -or $v1 -ne $v3){
        throw "多份插件清单版本不一致，暂停安装或切换：plugin.json=$v1, .codex-plugin/plugin.json=$v2, server.py=$v3"
    }
    return $v1
}

function Restore-BackupDirectory([string]$BackupDir,[string]$DestDir,[string[]]$ManagedFiles){
    if(!(Test-Path -LiteralPath $BackupDir -PathType Container)){
        throw "回退失败：备份目录不存在 $BackupDir"
    }
    Assert-NoReparse $BackupDir "拒绝从链接备份目录回退 $BackupDir"
    $manifestFile=Join-Path $BackupDir 'backup_manifest.json'
    $manifest=$null
    if(Test-Path -LiteralPath $manifestFile){
        $manifest=Get-Content -LiteralPath $manifestFile -Raw -Encoding UTF8 | ConvertFrom-Json
    }
    [IO.Directory]::CreateDirectory($DestDir) | Out-Null
    $restored=@()
    foreach($name in ($ManagedFiles + @('mcp.json','ps_workspace.json','ai_workspace.json','cdr_workspace.json','deployment_manifest.json'))){
        $src=Join-Path $BackupDir $name
        $dst=Join-Path $DestDir $name
        if(Test-Path -LiteralPath $src -PathType Leaf){
            Assert-NoReparse $src "拒绝回退链接文件 $src"
            Assert-NoReparse $dst "拒绝覆盖链接目标 $dst"
            if($manifest -and $manifest.files -and $manifest.files.PSObject.Properties[$name]){
                $expected=$manifest.files.$name
                $actual=(Get-FileHash -LiteralPath $src -Algorithm SHA256).Hash
                if($actual -ne $expected){throw "备份校验失败，文件摘要不符：$src"}
            }
            [IO.File]::Copy($src,$dst,$true)
            $restored+=$name
        }
    }
    return $restored
}

$pluginVersion=Get-ManifestVersionCheck
$files=@('photoshop.jsx.in','photoshop.py','ps_client.py','worker.py','verify.py','server.py','illustrator.py','illustrator.jsx.in','ai_client.py','geometry.py','cdr.py','cdr_client.py')

$script=Join-Path $PSScriptRoot '..\skills\wenchuang-environment\scripts\environment.ps1'
$engine=(Get-Process -Id $PID).Path
$params=@('-Mode','Check','-Json')
if($Root){$params+=@('-Root',$Root)}
if($SoftwareRoot){$params+=@('-SoftwareRoot',$SoftwareRoot)}
$inventory=& $engine -NoProfile -NonInteractive -File $script @params | ConvertFrom-Json
if($LASTEXITCODE -ne 0 -or !$inventory.runtime.private -or $inventory.runtime.pdf_test -ne 'ok' -or !$inventory.runtime.packages.pywin32){
    throw '请先跑环境助手，选择运行环境并完成补齐。'
}
$root=$inventory.root
$targetBase=if($DeployRoot){[IO.Path]::GetFullPath($DeployRoot)}else{$root}
$python=$inventory.runtime.executable
$blender=($inventory.apps | Where-Object name -eq 'Blender').path
$parent=Join-Path $targetBase 'mcp'
$dest=Join-Path $parent 'product-ref'

if($Rollback){
    Assert-NoReparse $parent "拒绝写入链接目录 $parent"
    Assert-NoReparse $dest "拒绝写入链接目录 $dest"
    $restored=Restore-BackupDirectory $Rollback $dest $files
    $cfgPath=Join-Path $dest 'mcp.json'
    $verifyPath=Join-Path $dest 'verify.py'
    if((Test-Path -LiteralPath $cfgPath) -and (Test-Path -LiteralPath $verifyPath)){
        & $python -I -B $verifyPath $cfgPath | Out-Null
        if($LASTEXITCODE -ne 0){throw '回退后 MCP 复验失败，请检查备份与运行环境'}
    }
    Write-Output ("已回退备份 {0}，恢复 {1} 个文件" -f $Rollback,$restored.Count)
    return
}

if($Uninstall){
    Assert-NoReparse $parent "拒绝操作链接目录 $parent"
    Assert-NoReparse $dest "拒绝操作链接目录 $dest"
    if(!(Test-Path -LiteralPath $dest -PathType Container)){
        Write-Output "未找到已部署目录 $dest，无需卸载"
        return
    }
    $deployManifestPath=Join-Path $dest 'deployment_manifest.json'
    if(!(Test-Path -LiteralPath $deployManifestPath -PathType Leaf)){
        throw "缺少 deployment_manifest.json，无法确认托管文件边界，停止卸载以防误删"
    }
    $deployManifest=Get-Content -LiteralPath $deployManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $unBackup=Join-Path $parent ('uninstall-backup-'+[guid]::NewGuid().ToString('N'))
    [IO.Directory]::CreateDirectory($unBackup) | Out-Null
    $keptLocal=@()
    $removed=@()
    foreach($file in $files){
        $target=Join-Path $dest $file
        if(!(Test-Path -LiteralPath $target -PathType Leaf)){continue}
        Assert-NoReparse $target "拒绝操作链接文件 $target"
        [IO.File]::Copy($target,(Join-Path $unBackup $file),$true)
        $actual=(Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash
        $expected=if($deployManifest.files.PSObject.Properties[$file]){$deployManifest.files.$file}else{$null}
        if($expected -and $actual -eq $expected){
            [IO.File]::Delete($target)
            $removed+=$file
        }else{
            $keptLocal+=$file
        }
    }
    foreach($meta in @('mcp.json','deployment_manifest.json')){
        $mp=Join-Path $dest $meta
        if(Test-Path -LiteralPath $mp -PathType Leaf){
            [IO.File]::Copy($mp,(Join-Path $unBackup $meta),$true)
            [IO.File]::Delete($mp)
        }
    }
    Write-Output ("卸载完成：已移除 {0} 个托管文件，保留本地修改 {1} 个，备份位于 {2}" -f $removed.Count,$keptLocal.Count,$unBackup)
    return
}

$server=Join-Path $dest 'server.py'
$cfg=Join-Path $dest 'mcp.json'
if((Test-Path -LiteralPath $cfg) -and (Get-Content $cfg -Raw -Encoding UTF8 | ConvertFrom-Json).mcpServers.'product-ref'.args[2] -ne $server){
    throw '配置文件不属于本插件，停止写入'
}

$oldHashes=@{
    'photoshop.jsx.in'=@('F3C1BAE3B830885A0B87D93EA176ED4775CF3C949CF600FEA674CAC5D776B669')
    'photoshop.py'=@('FF1294129EFB71B6D0D70179DD3317B08A8225E1CDB657347CA5D9D91A84FED8')
    'ps_client.py'=@('FA1AE82D65A4FD5D88955F5B77873BA2D120B2D4A41F20A95638C39974172E8A')
    'server.py'=@('E2E2C9F51E10FD6C2B9154D68F68C38CC28279CC3276340036444311B7149412','4D08DA4B6F3FF3D2932D3FBD85742DABD5C0F64F330CB17E7E28230872571B08','26094D1C5D63CB7C20E66D2F36DC7C257C9DDCCD9E32E29705CB8982B3F81848','FC2E9F6F1B612EB3EF9CE5BD22913584C80097EE7B4F5E5A31C4CCF2963930BD','8D74CFBDC602E340A57DFEF0576741620D491F04C7BDC7C55ED7D0E0BF14C144','1F89D4C23BB6D05EA047BB87EDB2A442BC6B225F9A2DDE137CFC4C6ECCAD204F','6D1549068E167F148DC9D66E37235B00BDC5573BF57BA71037344D5F72EA2CB4')
    'verify.py'=@('A5A605D6097A8332152DB5823D063B18DA5A226AE22E4998C82A25C872B45395','915F67EB71E1D62ED0A2CAB77F6F93DA85D5711BF252AB0DC51C16A158E5A634','FC7A78E7DA9ABC52A0FC0828CECA89D4F92DB5E63906BD898F40F5548F4DD996','3D3D7BA54E852572841CEB2EE3DCC969EACE18B234B17696879021EE23F0B67C','88A33DA61044ED872EF7224371C373F73B95DC9572283CE78B3C60DE81677C04','E0123DF830C3F77122BEB295D5DE0FD42DD68577C0B2A2FE4D682B525C246832')
    'worker.py'=@('172A93D64B23788B85EDCDF999D32394BE343BB7CF4B931732B5CC359790E0F7','ECC7019C81D961A5BCBC92CD2AF63EF9004E4E8797F023005859CDC77DFC8364','6E854E9FC66434A9D393ED0A47A074DB82F1AC654144BDED6DCB15D1D0D1378B','3ACF37E5057F483ABE20E2CB4BC5E6D226B16D87B4BFE9A15721A5F759DEFF99','15FF293B788704CDFB62D391D91C30C193527A1F1761E58D0E7823710CD2B313')
    'illustrator.py'=@('3497DD465FBDCFF9FE88363F66E2330FC9C9AC5F00C5A056082BCB1EA05F0F05')
    'illustrator.jsx.in'=@('2C82C15B566EAAB51A1E552051CE46BFA8FBBADAD16A575A881FB98360C92687')
    'ai_client.py'=@('E5A9AB417F0372EF30662C31985C1DAF79776F74C9440C95B46BCF145967F774')
    'geometry.py'=@('7F88CA6971B38488B68678BE52E4103F84332DC69EDBE288322315D2E6074F0D','C04700A2B47141740665CB181FB7C5D324E921B57895813F1C851F9AA5EAE946')
    'cdr.py'=@('D542B2935789B51BBEA61A06AD8AE65D32A2A47B1BE13DC14E61241DFE5D96B6','7C520A81967489B1A87BDA17E7316B2FD284414CA03486796B31214BA3161CF4','664ECE30D762DF2E22D78F85D76484E11A9E8253038562655A729011DA41550A','77C3F268AD2C554025FC7208A53CCA2873B8CADF57467801B0D4A610F71895A1')
    'cdr_client.py'=@('6CE1F65F868F575D7AA52390D8DB48412CFABA682B79BA98F2096FDBA4ED8FA3')
}

$existingManifest=$null
$deployManifestPath=Join-Path $dest 'deployment_manifest.json'
if(Test-Path -LiteralPath $deployManifestPath -PathType Leaf){
    try{$existingManifest=Get-Content -LiteralPath $deployManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json}catch{$existingManifest=$null}
}

$geometrySource=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\skills\wenchuang-design\scripts\geometry.py'))
$psSettings=Join-Path $dest 'ps_workspace.json'
if($PhotoshopRoot){
    $psFolder=Get-Item -LiteralPath $PhotoshopRoot
    if(!$psFolder.PSIsContainer -or ($psFolder.Attributes -band [IO.FileAttributes]::ReparsePoint) -or !$psFolder.Parent -or $psFolder.FullName -notmatch '^[a-zA-Z]:' -or $psFolder.FullName.Contains('设计资源库')){throw '请选择独立的本地 Photoshop 工作目录'}
    Assert-NoReparse $psSettings '工作区配置不允许链接'
    if((Test-Path -LiteralPath $psSettings) -and (Get-Content -LiteralPath $psSettings -Raw -Encoding UTF8 | ConvertFrom-Json).root -ne $psFolder.FullName -and !$Upgrade){throw '现有 Photoshop 工作区不同，请先确认后加 -Upgrade'}
}
$aiSettings=Join-Path $dest 'ai_workspace.json'
if($IllustratorRoot){
    $aiFolder=Get-Item -LiteralPath $IllustratorRoot
    if(!$aiFolder.PSIsContainer -or ($aiFolder.Attributes -band [IO.FileAttributes]::ReparsePoint) -or !$aiFolder.Parent -or $aiFolder.FullName -notmatch '^[a-zA-Z]:' -or $aiFolder.FullName.Contains('设计资源库')){throw '请选择独立的本地 Illustrator 工作目录'}
    Assert-NoReparse $aiSettings '工作区配置不允许链接'
    if((Test-Path -LiteralPath $aiSettings) -and (Get-Content -LiteralPath $aiSettings -Raw -Encoding UTF8 | ConvertFrom-Json).root -ne $aiFolder.FullName -and !$Upgrade){throw '现有 Illustrator 工作区不同，请先确认后加 -Upgrade'}
}
$cdrSettings=Join-Path $dest 'cdr_workspace.json'
if($CorelDRAWRoot){
    $cdrFolder=Get-Item -LiteralPath $CorelDRAWRoot
    if(!$cdrFolder.PSIsContainer -or ($cdrFolder.Attributes -band [IO.FileAttributes]::ReparsePoint) -or !$cdrFolder.Parent -or $cdrFolder.FullName -notmatch '^[a-zA-Z]:' -or $cdrFolder.FullName.Contains('设计资源库')){throw '请选择独立的本地 CorelDRAW 工作目录'}
    Assert-NoReparse $cdrSettings '工作区配置不允许链接'
    if((Test-Path -LiteralPath $cdrSettings) -and (Get-Content -LiteralPath $cdrSettings -Raw -Encoding UTF8 | ConvertFrom-Json).root -ne $cdrFolder.FullName -and !$Upgrade){throw '现有 CorelDRAW 工作区不同，请先确认后加 -Upgrade'}
}

$resolvedPsRoot=if($PhotoshopRoot){$psFolder.FullName}elseif(Test-Path -LiteralPath $psSettings){(Get-Content -LiteralPath $psSettings -Raw -Encoding UTF8 | ConvertFrom-Json).root}else{$null}
$resolvedAiRoot=if($IllustratorRoot){$aiFolder.FullName}elseif(Test-Path -LiteralPath $aiSettings){(Get-Content -LiteralPath $aiSettings -Raw -Encoding UTF8 | ConvertFrom-Json).root}else{$null}
$resolvedCdrRoot=if($CorelDRAWRoot){$cdrFolder.FullName}elseif(Test-Path -LiteralPath $cdrSettings){(Get-Content -LiteralPath $cdrSettings -Raw -Encoding UTF8 | ConvertFrom-Json).root}else{$null}

$environment=[ordered]@{}
if($blender){$environment.WENCHUANG_BLENDER=$blender}
if($resolvedPsRoot){$environment.WENCHUANG_PS_ROOT=$resolvedPsRoot}
if($resolvedAiRoot){$environment.WENCHUANG_AI_ROOT=$resolvedAiRoot}
if($resolvedCdrRoot){$environment.WENCHUANG_CDR_ROOT=$resolvedCdrRoot}
$spec=[ordered]@{command=$python;args=@('-I','-B',$server);env=$environment}
$settings=[ordered]@{mcpServers=[ordered]@{'product-ref'=$spec}} | ConvertTo-Json -Depth 6

function Test-KnownManagedHash([string]$FileName,[string]$Hash){
    if($oldHashes.ContainsKey($FileName) -and ($Hash -in $oldHashes[$FileName])){return $true}
    if($existingManifest -and $existingManifest.files -and $existingManifest.files.PSObject.Properties[$FileName]){
        if($existingManifest.files.$FileName -eq $Hash){return $true}
    }
    return $false
}

$changes=@()
$reused=@()
$conflicts=@()
foreach($file in $files){
    $source=if($file -eq 'geometry.py'){$geometrySource}else{Join-Path $PSScriptRoot $file}
    $target=Join-Path $dest $file
    if(Test-Path -LiteralPath $target){
        Assert-NoReparse $target "拒绝覆盖链接 $target"
        $hash=(Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash
        if((Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash -eq $hash){
            $reused+=$file
            continue
        }
        $known=Test-KnownManagedHash $file $hash
        if(!$Upgrade -or !$known){
            $conflicts+=$file
            if(!$Preview){
                throw "未覆盖 $target（疑似本地改动或未知版本）。升级已知旧版可加 -Upgrade，本地修改请先核实并保留差异。"
            }
            continue
        }
    }
    $changes+=$file
}

if($Preview){
    $plan=[ordered]@{
        mode='preview'
        plugin_version=$pluginVersion
        existing_version=if($existingManifest){$existingManifest.version}else{$null}
        deploy_dir=$dest
        will_write=$changes
        will_reuse=$reused
        conflicts=$conflicts
    }
    Write-Output ($plan | ConvertTo-Json -Depth 5)
    return
}

foreach($entry in @($parent,$dest)){
    Assert-NoReparse $entry "拒绝写入链接目录 $entry"
    [IO.Directory]::CreateDirectory($entry) | Out-Null
}

$backup=$null
if($Upgrade -and $changes.Count){
    $backup=Join-Path $parent ('backup-'+[guid]::NewGuid().ToString('N'))
    [IO.Directory]::CreateDirectory($backup) | Out-Null
    $backupHashes=[ordered]@{}
    foreach($file in ($files+@('mcp.json','ps_workspace.json','ai_workspace.json','cdr_workspace.json','deployment_manifest.json'))){
        $entry=Join-Path $dest $file
        if(Test-Path -LiteralPath $entry -PathType Leaf){
            $dstFile=Join-Path $backup $file
            [IO.File]::Copy($entry,$dstFile,$true)
            $backupHashes[$file]=(Get-FileHash -LiteralPath $dstFile -Algorithm SHA256).Hash
        }
    }
    $bManifest=[ordered]@{
        created_at=(Get-Date -Format 'o')
        previous_version=if($existingManifest){$existingManifest.version}else{'unknown'}
        target_version=$pluginVersion
        files=$backupHashes
    }
    [IO.File]::WriteAllText((Join-Path $backup 'backup_manifest.json'),($bManifest | ConvertTo-Json -Depth 5),[Text.UTF8Encoding]::new($false))
    Write-Output "升级前备份 $backup"
}

try{
    foreach($file in $changes){
        $source=if($file -eq 'geometry.py'){$geometrySource}else{Join-Path $PSScriptRoot $file}
        $target=Join-Path $dest $file
        if(Test-Path -LiteralPath $target){
            $curHash=(Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash
            if(!$backup -or !(Test-KnownManagedHash $file $curHash)){throw "目标已变更 $target"}
            $tmpFile=Join-Path $dest ([guid]::NewGuid().ToString('N')+'.tmp')
            [IO.File]::Copy($source,$tmpFile)
            try{[IO.File]::Replace($tmpFile,$target,$null)}catch{[IO.File]::Copy($tmpFile,$target,$true);[IO.File]::Delete($tmpFile)}
        }else{
            [IO.File]::Copy($source,$target)
        }
    }
    if($PhotoshopRoot){
        [IO.File]::WriteAllText($psSettings,(@{root=$psFolder.FullName} | ConvertTo-Json),[Text.UTF8Encoding]::new($false))
    }
    if($IllustratorRoot){
        [IO.File]::WriteAllText($aiSettings,(@{root=$aiFolder.FullName} | ConvertTo-Json),[Text.UTF8Encoding]::new($false))
    }
    if($CorelDRAWRoot){
        [IO.File]::WriteAllText($cdrSettings,(@{root=$cdrFolder.FullName} | ConvertTo-Json),[Text.UTF8Encoding]::new($false))
    }
    [IO.File]::WriteAllText($cfg,$settings,[Text.UTF8Encoding]::new($false))
    $verify=Join-Path $dest 'verify.py'
    & $python -I -B $verify $cfg
    if($LASTEXITCODE -ne 0){throw 'MCP 自检失败，未注册'}
}catch{
    $errMsg=$_.Exception.Message
    if($backup -and (Test-Path -LiteralPath $backup -PathType Container)){
        $rbOk=$false
        $rbErr=''
        try{
            Restore-BackupDirectory $backup $dest $files | Out-Null
            $rbOk=$true
        }catch{
            $rbErr=$_.Exception.Message
        }
        if($rbOk){
            throw "$errMsg（已自动从备份 $backup 回退上一可用版本）"
        }else{
            throw "$errMsg；自动回退异常：$rbErr（备份位于 $backup）"
        }
    }
    throw
}

$deployedHashes=[ordered]@{}
foreach($file in $files){
    $fp=Join-Path $dest $file
    if(Test-Path -LiteralPath $fp -PathType Leaf){
        $deployedHashes[$file]=(Get-FileHash -LiteralPath $fp -Algorithm SHA256).Hash
    }
}
$manifestObj=[ordered]@{
    name='product-ref'
    version=$pluginVersion
    deployed_at=(Get-Date -Format 'o')
    runtime_executable=$python
    pending_restart_verification=$true
    files=$deployedHashes
}
[IO.File]::WriteAllText($deployManifestPath,($manifestObj | ConvertTo-Json -Depth 5),[Text.UTF8Encoding]::new($false))

if($Antigravity -or $AntigravityPluginDir){
    $agyDir=if($AntigravityPluginDir){[IO.Path]::GetFullPath($AntigravityPluginDir)}else{[IO.Path]::GetFullPath((Join-Path $HOME '.gemini\config\plugins\product-ref'))}
    Assert-NoReparse $agyDir "拒绝写入链接插件目录 $agyDir"
    $agyManifestPath=Join-Path $agyDir 'plugin.json'
    if(!(Test-Path -LiteralPath $agyManifestPath -PathType Leaf)){
        throw "未找到 Antigravity 插件目录或 plugin.json：$agyDir"
    }
    $agyManifest=Get-Content -LiteralPath $agyManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if($agyManifest.name -ne 'product-ref'){
        throw "目标目录不是 product-ref 插件：$agyDir"
    }
    $pluginsRoot=Split-Path -Parent $agyDir
    if(Test-Path -LiteralPath $pluginsRoot -PathType Container){
        $colliding=@()
        foreach($sib in (Get-ChildItem -LiteralPath $pluginsRoot -Directory -Force)){
            if($sib.FullName -eq $agyDir){continue}
            $sibManifest=Join-Path $sib.FullName 'plugin.json'
            if(Test-Path -LiteralPath $sibManifest -PathType Leaf){
                try{
                    $sm=Get-Content -LiteralPath $sibManifest -Raw -Encoding UTF8 | ConvertFrom-Json
                    if($sm.name -eq 'product-ref'){$colliding+=$sib.FullName}
                }catch{}
            }
        }
        if($colliding.Count -gt 0){
            throw ("检测到同级 plugins 目录下存在同名冲突目录（会导致 Antigravity 静默丢弃正式插件），请先将其移出 plugins 目录（如移至 plugins_backup）：" + ($colliding -join '; '))
        }
    }
    $agyMcpCfg=Join-Path $agyDir 'mcp_config.json'
    Assert-NoReparse $agyMcpCfg "拒绝覆盖链接配置文件 $agyMcpCfg"
    if(Test-Path -LiteralPath $agyMcpCfg -PathType Leaf){
        $oldRaw=Get-Content -LiteralPath $agyMcpCfg -Raw -Encoding UTF8
        if($oldRaw -match '<独立运行环境>'){
            $tplBak=Join-Path $agyDir 'mcp_config.json.bak_占位符模板'
            if(!(Test-Path -LiteralPath $tplBak)){
                [IO.File]::WriteAllText($tplBak,$oldRaw,[Text.UTF8Encoding]::new($false))
            }
        }
    }
    [IO.File]::WriteAllText($agyMcpCfg,$settings+"`n",[Text.UTF8Encoding]::new($false))
    & $python -I -B $verify $agyMcpCfg | Out-Null
    if($LASTEXITCODE -ne 0){throw "Antigravity 插件 mcp_config.json 自检失败：$agyMcpCfg"}
    Write-Output "Antigravity MCP config: $agyMcpCfg"
}
if($Codex){
    $old=& codex mcp get product-ref --json 2>$null
    if($LASTEXITCODE -eq 0){
        $old=$old | ConvertFrom-Json
        if($old.transport.command -ne $python -or ($old.transport.args -join '|') -ne ($spec.args -join '|') -or $old.transport.env.WENCHUANG_BLENDER -ne $blender -or !$old.enabled){throw 'Codex 中有不同的同名配置，未覆盖，请先核实路径及启用状态。'}
        Write-Output 'Codex 已注册同一服务。'
    }else{
        $cli=@('mcp','add','product-ref')
        if($blender){$cli+=@('--env',"WENCHUANG_BLENDER=$blender")}
        $cli+=@('--',$python,'-I','-B',$server)
        & codex @cli
        if($LASTEXITCODE -ne 0){throw 'Codex 注册失败，通用 MCP 配置已保留'}
    }
}
if($TestAll){
    & $python -I -B $verify $cfg --connect all --report (Join-Path $dest 'connections.json')
    if($LASTEXITCODE -ne 0){throw '部分应用没有返回有效版本或文档状态，请查看 connections.json'}
}
Write-Output "MCP config: $cfg"
