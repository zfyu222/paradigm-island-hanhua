param(
    [string]$Changes,
    [string]$Output
)

$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot
$workspace = Split-Path (Split-Path $project)
Add-Type -Path (Join-Path $workspace 'Tools/XUnity.AutoTranslator/libs/Mono.Cecil.dll')
$assembly = Join-Path $project 'Game/ParadigmIsland_Data/Managed/Assembly-CSharp.dll'

# Verified display-only ldstr sites in Steam build 21259010.
$sites = [ordered]@{
    '06000177:0041' = 'Dice difficulty'
    '06000178:0035' = 'Dice outcome'
    '06000178:006F' = 'Dice outcome'
    '06000257:0019' = 'Passive skill outcome, appended to skill name'
    '06000258:0019' = 'Passive skill outcome, appended to skill name'
    '06000829:0088' = 'Relationship notification, appended to actor name'
    '060003D0:0022' = 'Save slot playtime'
    '060004B2:0015' = 'Item use, pill bottle'
    '060004B2:0038' = 'Item use, pill bottle'
    '060004B3:0015' = 'Item use, rum'
    '060004B3:0038' = 'Item use, rum'
    '060004B4:0007' = 'Item use, banana'
    '060004B5:0007' = 'Item use, robot head'
    '060004B6:0007' = 'Item use, seashell'
    '060004B7:0007' = 'Item use'
    '060004EB:0034' = 'Skill level label'
    '060005F7:0001' = 'Input prompt, bear name'
    '060005F7:000C' = 'Input placeholder, bear name'
    '06000617:0030' = 'Interaction, sunlight'
    '06000628:0030' = 'Interaction, water'
}

$resolver = [Mono.Cecil.DefaultAssemblyResolver]::new()
$resolver.AddSearchDirectory((Split-Path $assembly))
$parameters = [Mono.Cecil.ReaderParameters]::new()
$parameters.AssemblyResolver = $resolver
$module = [Mono.Cecil.ModuleDefinition]::ReadModule($assembly, $parameters)
try {
    $translated = @{}
    $patchedMethods = @{}
    if ($Changes -or $Output) {
        if (-not $Changes -or -not $Output -or (Test-Path -LiteralPath $Output)) {
            throw 'Provide changes and a new output file together'
        }
        foreach ($row in (Get-Content -LiteralPath $Changes -Raw -Encoding utf8 | ConvertFrom-Json)) {
            if (-not $sites.Contains($row.site) -or $translated.ContainsKey($row.site)) {
                throw "Unknown or duplicate display string site $($row.site)"
            }
            $translated[$row.site] = $row
        }
    }
    $rows = foreach ($site in $sites.GetEnumerator()) {
        $token, $offset = $site.Key.Split(':')
        $method = $module.LookupToken([Convert]::ToInt32($token, 16))
        $instructions = @($method.Body.Instructions | Where-Object Offset -eq ([Convert]::ToInt32($offset, 16)))
        if ($instructions.Count -ne 1 -or $instructions[0].OpCode.Code -ne [Mono.Cecil.Cil.Code]::Ldstr) {
            throw "Expected display string at $($method.FullName) $($site.Key)"
        }
        [pscustomobject]@{
            resource = 'Managed/Assembly-CSharp.dll#' + $site.Key
            source = $instructions[0].Operand
            scene = $method.FullName
            note = $site.Value
        }
        if ($translated.ContainsKey($site.Key)) {
            $row = $translated[$site.Key]
            if ($instructions[0].Operand -cne $row.source) {
                throw "Original managed string changed at $($site.Key)"
            }
            $instructions[0].Operand = [string]$row.target
            $patchedMethods[$site.Key] = $method.FullName
        }
    }
    if ($Output) {
        $module.Write($Output)
        $written = [Mono.Cecil.ModuleDefinition]::ReadModule($Output)
        $verificationMethods = @{}
        foreach ($type in $written.GetTypes()) {
            foreach ($method in $type.Methods) {
                $verificationMethods[$method.FullName] = $method
            }
        }
        foreach ($row in $translated.Values) {
            $offset = $row.site.Split(':')[1]
            $method = $verificationMethods[$patchedMethods[$row.site]]
            $actual = @($method.Body.Instructions | Where-Object Offset -eq ([Convert]::ToInt32($offset, 16)))
            if ($actual.Count -ne 1 -or $actual[0].Operand -cne $row.target) {
                throw "Failed verification at $($row.site)"
            }
        }
    } else {
        ConvertTo-Json -InputObject @($rows) -Depth 3 -Compress
    }
} finally {
    if ($module -is [IDisposable]) { ([IDisposable]$module).Dispose() }
}
