# Relinks the compiled objects with other linker settings and compares each result
# with the official DLL. Run from the cake folder, after the normal build and comparison.
$ErrorActionPreference = 'Stop'
$sources = ([xml](Get-Content cake.vcxproj)).Project.ItemGroup.ClCompile.Include | Where-Object { $_ }
$objects = $sources | ForEach-Object { "obj\$([IO.Path]::GetFileNameWithoutExtension($_)).obj" }
$variants = [ordered]@{
    incremental = @('/LTCG:INCREMENTAL')
    threads1    = @('/LTCG', '/CGTHREADS:1')
    threads8    = @('/LTCG', '/CGTHREADS:8')
}
foreach ($name in $variants.Keys) {
    $dir = "..\report\variants\$name"
    New-Item -ItemType Directory -Force $dir | Out-Null
    $settings = $variants[$name]
    link /nologo /DLL @settings /OPT:REF /OPT:ICF /SUBSYSTEM:WINDOWS /FORCE:MULTIPLE /DEF:cakedll.def `
        "/MAP:$dir\cake.map" "/OUT:$dir\cake.dll" @objects `
        egdb64.lib kernel32.lib user32.lib advapi32.lib shell32.lib shlwapi.lib
    if ($LASTEXITCODE -ne 0) { Write-Host "::warning::Link variant $name failed"; continue }
    python ..\third_party\cake-src\compare.py ..\third_party\cake\cake_189k.dll "$dir\cake.dll" "$dir\cake.map" "$dir\functions" |
        Set-Content "$dir\functions.md" -Encoding utf8
    "## Link variant: $name" >> $env:GITHUB_STEP_SUMMARY
    Get-Content "$dir\functions.md" | Select-String 'Functions:|cake_getmove|booklookup' |
        ForEach-Object Line >> $env:GITHUB_STEP_SUMMARY
}
