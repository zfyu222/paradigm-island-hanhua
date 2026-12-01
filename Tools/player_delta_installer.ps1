param([Parameter(Mandatory)][ValidateSet('install','uninstall')][string]$Action)
$ErrorActionPreference = 'Stop'

function Get-Sha([string]$Path) {
    if ([IO.File]::Exists($Path)) {
        $stream = [IO.File]::OpenRead($Path)
        $sha256 = [Security.Cryptography.SHA256]::Create()
        try {
            return [BitConverter]::ToString($sha256.ComputeHash($stream)).Replace('-', '')
        } finally {
            $sha256.Dispose()
            $stream.Dispose()
        }
    }
}

function Get-SafePath([string]$Base, [string]$Relative) {
    if ([IO.Path]::IsPathRooted($Relative) -or $Relative -match '(^|[/\\])\.\.?([/\\]|$)|:') {
        throw "无效的文件路径：$Relative"
    }
    if (([IO.File]::GetAttributes($Base) -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
        throw "补丁根目录包含目录联接：$Base"
    }
    $cursor = $Base
    foreach ($segment in ($Relative -split '[/\\]')) {
        $cursor = Join-Path $cursor $segment
        if ((Test-Path -LiteralPath $cursor) -and
            (([IO.File]::GetAttributes($cursor) -band [IO.FileAttributes]::ReparsePoint) -ne 0)) {
            throw "补丁文件路径包含目录联接：$Relative"
        }
    }
    return $cursor
}

function Publish-Checked([string]$Source, [string]$Target, [string]$Hash) {
    $folder = Split-Path -Parent $Target
    $null = [IO.Directory]::CreateDirectory($folder)
    $temporary = Join-Path $folder ([IO.Path]::GetRandomFileName())
    try {
        [IO.File]::Copy($Source, $temporary)
        if ((Get-Sha $temporary) -ne $Hash) { throw '写入文件校验失败。' }
        if ([IO.File]::Exists($Target)) {
            [IO.File]::Replace($temporary, $Target, [NullString]::Value)
        } else {
            [IO.File]::Move($temporary, $Target)
        }
    } finally {
        if ([IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) }
    }
}

function Assert-GameClosed {
    $executable = Join-Path $root 'ParadigmIsland.exe'
    foreach ($process in (Get-Process -Name 'ParadigmIsland' -ErrorAction SilentlyContinue)) {
        if (!$process.Path -or $process.Path -eq $executable) {
            throw '请先退出游戏，再运行脚本。'
        }
    }
}

try {
    $root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
    $manifest = Get-Content -LiteralPath (Join-Path $root 'PATCH_MANIFEST.json') -Raw -Encoding UTF8 |
        ConvertFrom-Json
    if ($manifest.exe -ne 'ParadigmIsland.exe' -or
        (Get-Sha (Get-SafePath $root $manifest.exe)) -ne $manifest.exe_sha256 -or !$manifest.files) {
        throw '请将补丁解压到受支持版本的游戏目录。'
    }
    Assert-GameClosed
    $state = Get-SafePath $root '.zfy-paradigm-island'
    $null = [IO.Directory]::CreateDirectory($state)
    $lock = [IO.File]::Open((Get-SafePath $state 'install.lock'), 'OpenOrCreate', 'Write', 'None')
    $scratch = Get-SafePath $state ([Guid]::NewGuid().ToString('N'))
    $null = [IO.Directory]::CreateDirectory($scratch)
    $operations = [Collections.Generic.List[object]]::new()
    $seen = @{}
    foreach ($entry in $manifest.files) {
        if ($entry.path -notmatch '^ParadigmIsland_Data/' -or
            $entry.archive_path -notmatch '^汉化文件/[0-9]+\.delta$') {
            throw '补丁清单包含无效文件。'
        }
        $target = Get-SafePath $root $entry.path
        if ($seen.ContainsKey($target)) { throw '补丁清单包含重复文件。' }
        $seen[$target] = $true
        $prior = Get-Sha $target
        if (!$prior -or $prior -notin @($entry.source_sha256, $entry.target_sha256, $entry.previous_target_sha256)) {
            throw "游戏文件与支持的版本不匹配：$($entry.path)"
        }
        $backup = Get-SafePath $state ('original/' + $entry.path)
        $backupHash = Get-Sha $backup
        if ($backupHash -and $backupHash -ne $entry.source_sha256) { throw '原版备份校验失败。' }
        if ($prior -ne $entry.source_sha256 -and !$backupHash) {
            throw '缺少原版备份，请通过 Steam 验证游戏文件完整性后重新安装。'
        }
        $next = if ($Action -eq 'install') { $entry.target_sha256 } else { $entry.source_sha256 }
        if ($prior -eq $next) { continue }
        $delta = Get-SafePath $root $entry.archive_path
        if ($Action -eq 'install' -and (Get-Sha $delta) -ne $entry.sha256) {
            throw '补丁文件不完整，请重新解压。'
        }
        $operations.Add([pscustomobject]@{
            target = $target; backup = $backup; delta = $delta; original = $entry.source_sha256
            prior = $prior; next = $next; staged = Join-Path $scratch ("next-" + $operations.Count)
            rollback = Join-Path $scratch ("prior-" + $operations.Count)
        })
    }
    if ($Action -eq 'install' -and $operations.Count) {
        Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;

public static class ParadigmDelta {
    [StructLayout(LayoutKind.Sequential)]
    private struct Input {
        public IntPtr Pointer;
        public UIntPtr Length;
        public int Editable;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Output {
        public IntPtr Pointer;
        public UIntPtr Length;
    }

    [DllImport("msdelta.dll", SetLastError = true)]
    private static extern bool ApplyDeltaB(long flags, Input source, Input delta, out Output output);

    [DllImport("msdelta.dll")]
    private static extern bool DeltaFree(IntPtr pointer);

    private static void ApplyChunk(byte[] source, byte[] delta, Stream outputStream) {
        var sourceHandle = GCHandle.Alloc(source, GCHandleType.Pinned);
        GCHandle deltaHandle = default(GCHandle);
        Output output = default(Output);
        try {
            deltaHandle = GCHandle.Alloc(delta, GCHandleType.Pinned);
            var original = new Input { Pointer = sourceHandle.AddrOfPinnedObject(), Length = (UIntPtr)source.Length };
            var patch = new Input { Pointer = deltaHandle.AddrOfPinnedObject(), Length = (UIntPtr)delta.Length };
            if (!ApplyDeltaB(0, original, patch, out output)) throw new Win32Exception();
            byte[] result = new byte[checked((int)output.Length.ToUInt64())];
            Marshal.Copy(output.Pointer, result, 0, result.Length);
            outputStream.Write(result, 0, result.Length);
        } finally {
            if (output.Pointer != IntPtr.Zero) DeltaFree(output.Pointer);
            if (deltaHandle.IsAllocated) deltaHandle.Free();
            sourceHandle.Free();
        }
    }

    public static void Apply(string sourcePath, string deltaPath, string outputPath) {
        using (var source = new BinaryReader(File.OpenRead(sourcePath)))
        using (var patch = new BinaryReader(File.OpenRead(deltaPath)))
        using (var result = File.Open(outputPath, FileMode.CreateNew)) {
            if (patch.ReadUInt32() != 0x31444950) throw new InvalidDataException("Invalid PID1 header");
            while (patch.BaseStream.Position < patch.BaseStream.Length) {
                long offset = patch.ReadInt64();
                int sourceSize = patch.ReadInt32();
                int deltaSize = patch.ReadInt32();
                if (offset < 0 || sourceSize < 0 || sourceSize > 16777216 ||
                    offset > source.BaseStream.Length - sourceSize ||
                    deltaSize <= 0 || deltaSize > 33554432)
                    throw new InvalidDataException("Invalid PID1 chunk");
                source.BaseStream.Position = offset;
                byte[] sourceBytes = source.ReadBytes(sourceSize);
                byte[] deltaBytes = patch.ReadBytes(deltaSize);
                if (sourceBytes.Length != sourceSize || deltaBytes.Length != deltaSize)
                    throw new EndOfStreamException();
                ApplyChunk(sourceBytes, deltaBytes, result);
            }
        }
    }
}
'@
    }
    foreach ($op in $operations) {
        if ($Action -eq 'install') {
            if (!(Get-Sha $op.backup)) { Publish-Checked $op.target $op.backup $op.original }
            [ParadigmDelta]::Apply($op.backup, $op.delta, $op.staged)
            if ($op.prior -eq $op.original) { $op.rollback = $op.backup }
            else { Publish-Checked $op.target $op.rollback $op.prior }
        } else {
            $op.staged = $op.backup
            Publish-Checked $op.target $op.rollback $op.prior
        }
        if ((Get-Sha $op.staged) -ne $op.next) { throw '重建文件校验失败。' }
    }
    Assert-GameClosed
    $completed = [Collections.Generic.List[object]]::new()
    try {
        foreach ($op in $operations) {
            if ((Get-Sha $op.target) -ne $op.prior) { throw "文件已改变：$($op.target)" }
            Publish-Checked $op.staged $op.target $op.next
            $completed.Add($op)
        }
    } catch {
        for ($i = $completed.Count - 1; $i -ge 0; $i--) {
            $op = $completed[$i]
            Publish-Checked $op.rollback $op.target $op.prior
        }
        throw
    }
    if ($Action -eq 'install') { Write-Host '汉化安装完成，可以启动游戏。' }
    else { Write-Host '汉化卸载完成。' }
} catch {
    Write-Host $_.Exception.Message
    exit 1
} finally {
    if ($scratch -and [IO.Directory]::Exists($scratch)) {
        Get-ChildItem -LiteralPath $scratch -File | Remove-Item -Force
        [IO.Directory]::Delete($scratch)
    }
    if ($lock) { $lock.Dispose() }
}
