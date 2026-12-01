param(
    [Parameter(Mandatory)][string]$Assembly,
    [Parameter(Mandatory)][string]$Helper,
    [Parameter(Mandatory)][string]$Output
)
$ErrorActionPreference = 'Stop'
$workspace = Split-Path (Split-Path (Split-Path $PSScriptRoot))
Add-Type -Path (Join-Path $workspace 'Tools/XUnity.AutoTranslator/libs/MonoMod/Mono.Cecil.dll')
if (Test-Path -LiteralPath $Output) { throw 'Use a new staged assembly path' }

$module = [Mono.Cecil.ModuleDefinition]::ReadModule($Assembly)
$compiled = [Mono.Cecil.ModuleDefinition]::ReadModule($Helper)
try {
    $hostType = $module.GetType('VideoInitializer')
    $sourceType = $compiled.GetType('ParadigmCinematicSubtitles')
    if (!$hostType -or !$sourceType -or $module.GetType($sourceType.FullName) -or
        ($hostType.Methods | Where-Object Name -eq 'OnGUI')) {
        throw 'Unexpected subtitle host or already patched assembly'
    }
    $player = @($hostType.Fields | Where-Object {
        $_.Name -eq '_player' -and $_.FieldType.FullName -eq 'UnityEngine.Video.VideoPlayer'
    })
    if ($player.Count -ne 1) { throw 'VideoInitializer player field has changed' }

    $type = [Mono.Cecil.TypeDefinition]::new('', $sourceType.Name, $sourceType.Attributes,
        $module.ImportReference($sourceType.BaseType))
    $module.Types.Add($type)
    $fields = @{}
    foreach ($sourceField in $sourceType.Fields) {
        $field = [Mono.Cecil.FieldDefinition]::new($sourceField.Name, $sourceField.Attributes,
            $module.ImportReference($sourceField.FieldType))
        $type.Fields.Add($field)
        $fields.Add($sourceField.FullName, $field)
    }
    $methods = @{}
    foreach ($sourceMethod in $sourceType.Methods) {
        $method = [Mono.Cecil.MethodDefinition]::new($sourceMethod.Name, $sourceMethod.Attributes,
            $module.ImportReference($sourceMethod.ReturnType))
        foreach ($param in $sourceMethod.Parameters) {
            $method.Parameters.Add([Mono.Cecil.ParameterDefinition]::new(
                $param.Name, $param.Attributes, $module.ImportReference($param.ParameterType)))
        }
        $type.Methods.Add($method)
        $methods.Add($sourceMethod.FullName, $method)
    }
    foreach ($sourceMethod in $sourceType.Methods) {
        $method = $methods[$sourceMethod.FullName]
        $body = [Mono.Cecil.Cil.MethodBody]::new($method)
        $method.Body = $body
        $body.InitLocals = $sourceMethod.Body.InitLocals
        $body.MaxStackSize = $sourceMethod.Body.MaxStackSize
        foreach ($variable in $sourceMethod.Body.Variables) {
            $body.Variables.Add([Mono.Cecil.Cil.VariableDefinition]::new(
                $module.ImportReference($variable.VariableType)))
        }
        $instructions = @{}
        foreach ($old in $sourceMethod.Body.Instructions) {
            $clone = [Mono.Cecil.Cil.Instruction]::Create([Mono.Cecil.Cil.OpCodes]::Nop)
            $clone.OpCode = $old.OpCode
            $body.Instructions.Add($clone)
            $instructions.Add($old.Offset, $clone)
        }
        foreach ($old in $sourceMethod.Body.Instructions) {
            $operand = $old.Operand
            if ($operand -is [Mono.Cecil.Cil.Instruction]) {
                $operand = $instructions[$operand.Offset]
            } elseif ($operand -is [Mono.Cecil.Cil.Instruction[]]) {
                $operand = [Mono.Cecil.Cil.Instruction[]]@($operand | ForEach-Object {
                    $instructions[$_.Offset]
                })
            } elseif ($operand -is [Mono.Cecil.Cil.VariableDefinition]) {
                $operand = $body.Variables[$operand.Index]
            } elseif ($operand -is [Mono.Cecil.ParameterDefinition]) {
                $operand = $method.Parameters[$operand.Index]
            } elseif ($operand -is [Mono.Cecil.MethodReference]) {
                if ($methods.ContainsKey($operand.FullName)) { $operand = $methods[$operand.FullName] }
                else { $operand = $module.ImportReference($operand) }
            } elseif ($operand -is [Mono.Cecil.FieldReference]) {
                if ($fields.ContainsKey($operand.FullName)) { $operand = $fields[$operand.FullName] }
                else { $operand = $module.ImportReference($operand) }
            } elseif ($operand -is [Mono.Cecil.TypeReference]) {
                $operand = $module.ImportReference($operand)
            }
            $instructions[$old.Offset].Operand = $operand
        }
        foreach ($old in $sourceMethod.Body.ExceptionHandlers) {
            $handler = [Mono.Cecil.Cil.ExceptionHandler]::new($old.HandlerType)
            foreach ($boundary in @('TryStart','TryEnd','HandlerStart','HandlerEnd','FilterStart')) {
                if ($old.$boundary) { $handler.$boundary = $instructions[$old.$boundary.Offset] }
            }
            if ($old.CatchType) { $handler.CatchType = $module.ImportReference($old.CatchType) }
            $body.ExceptionHandlers.Add($handler)
        }
    }

    $draw = @($type.Methods | Where-Object Name -eq 'Draw')
    if ($draw.Count -ne 1 -or !$draw[0].IsStatic -or
        $draw[0].Parameters.Count -ne 1 -or $draw[0].Parameters[0].ParameterType.FullName -ne $player[0].FieldType.FullName) {
        throw 'Unexpected subtitle method signature'
    }
    $callback = [Mono.Cecil.MethodDefinition]::new('OnGUI',
        [Mono.Cecil.MethodAttributes]'Private, HideBySig', $module.TypeSystem.Void)
    $hostType.Methods.Add($callback)
    $il = $callback.Body.GetILProcessor()
    $il.Emit([Mono.Cecil.Cil.OpCodes]::Ldarg_0)
    $il.Emit([Mono.Cecil.Cil.OpCodes]::Ldfld, $player[0])
    $il.Emit([Mono.Cecil.Cil.OpCodes]::Call, $draw[0])
    $il.Emit([Mono.Cecil.Cil.OpCodes]::Ret)
    if ($module.AssemblyReferences.Name -contains $compiled.Assembly.Name.Name) {
        throw 'Unexpected dependency on the build-time subtitle helper assembly'
    }
    $module.Write($Output)
} finally {
    $compiled.Dispose()
    $module.Dispose()
}
