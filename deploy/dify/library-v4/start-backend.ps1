[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$ProjectPython,
    [Parameter(Mandatory)][string]$DataRoot,
    [Parameter(Mandatory)][string]$RerankerPath,
    [ValidateRange(1025, 65535)][int]$Port = 8770,
    [uri]$ChatOrigin = 'http://127.0.0.1',
    [string]$EmbeddingApi = 'http://127.0.0.1:11435',
    [string]$GenerationApi = 'http://127.0.0.1:11436',
    [uri]$MineruApi = 'http://127.0.0.1:8000',
    [string]$MineruAnalysisContainer = 'localmm-mineru-api',
    [string]$PandocRoot,
    [string]$PopplerBin,
    [string]$NativeRenderContainer,
    [string]$CodexWslDistro,
    [string]$CodexWslCli,
    [string]$CodexWslHome,
    [switch]$EnablePublicLookup,
    [switch]$SerialOllamaCancelFence,
    [switch]$LocalImageReading,
    [switch]$StudyBookmarks,
    [switch]$IncludeLessonGivens,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../../..')).Path
$pythonPath = (Resolve-Path -LiteralPath $ProjectPython).Path
$modelPath = (Resolve-Path -LiteralPath $RerankerPath).Path
$requestedRoot = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($DataRoot)
if (-not (Test-Path -LiteralPath (Join-Path $repoRoot 'src/localmm_rag/server.py') -PathType Leaf)) {
    throw 'Run the launcher from deploy/dify/library-v4 in the LocalMM-RAG repository.'
}
if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf) -or -not (Test-Path -LiteralPath $modelPath -PathType Container)) {
    throw 'Provide the project Python executable and pinned reranker directory.'
}
if (-not $ChatOrigin.IsAbsoluteUri -or $ChatOrigin.Scheme -ne 'http' -or -not $ChatOrigin.IsLoopback -or
    $ChatOrigin.AbsolutePath -ne '/' -or $ChatOrigin.UserInfo -or $ChatOrigin.Query -or $ChatOrigin.Fragment) {
    throw 'ChatOrigin must be an HTTP loopback origin without a path or credentials.'
}
if (-not $MineruApi.IsAbsoluteUri -or $MineruApi.Scheme -ne 'http' -or -not $MineruApi.IsLoopback -or
    $MineruApi.AbsolutePath -ne '/' -or $MineruApi.UserInfo -or $MineruApi.Query -or $MineruApi.Fragment) {
    throw 'MineruApi must be an HTTP loopback origin without a path or credentials.'
}
# Resolve both the requested root and paths the backend creates. Relative
# arguments follow PowerShell's location and existing junctions are refused.
$dataPathCheck = @'
from pathlib import Path
import sys

repo, requested = map(Path, sys.argv[1:])
root = requested.resolve()
if (root != requested or not root.drive or root.drive.startswith(chr(92) * 2)
        or root == Path(root.anchor) or root.is_relative_to(repo.resolve())):
    sys.exit('Use a direct private directory on a local drive outside the source repository.')
managed = ('library', 'learning_notes', 'chat_documents', 'workspace', 'workspace/data',
           'workspace/data/rag', 'workspace/data/rag/traces', 'workspace/data/rag/codex_jobs',
           'workspace/data/rag/codex_catalog', 'workspace/data/chat_attachments',
           'workspace/cache', 'workspace/cache/retrieval')
for entry in managed:
    path = root / entry
    if path.resolve() != path:
        sys.exit('A managed directory is redirected: ' + entry)
print(root)
'@
$privateRoot = & $pythonPath -I -B -X utf8 -c $dataPathCheck $repoRoot $requestedRoot
if ($LASTEXITCODE -ne 0) { throw 'DataRoot validation failed.' }

$serverArgs = @(
    '-B', '-X', 'utf8', '-m', 'localmm_rag.server', '--library-only',
    '--work-root', $privateRoot, '--library-root', (Join-Path $privateRoot 'library'),
    '--tools-root', (Join-Path $repoRoot 'tools'), '--reranker-path', $modelPath,
    '--notes-root', (Join-Path $privateRoot 'learning_notes'),
    '--embedding-api', $EmbeddingApi, '--generation-api', $GenerationApi,
    '--mineru-url', $MineruApi.GetLeftPart([UriPartial]::Authority),
    '--temporary-documents-root', (Join-Path $privateRoot 'chat_documents'),
    '--temporary-public-base-url', ($ChatOrigin.GetLeftPart([UriPartial]::Authority) + '/localmm/api/temporary-contexts'),
    '--port', [string]$Port, '--time-budget', '420', '--keep-alive', '15m'
)
if ($SerialOllamaCancelFence) {
    # The operator has verified one inference slot on each running Ollama endpoint.
    foreach ($address in @($EmbeddingApi, $GenerationApi)) {
        $endpoint = $null
        if (-not [Uri]::TryCreate($address, [UriKind]::Absolute, [ref]$endpoint) -or
            $endpoint.Scheme -ne 'http' -or -not $endpoint.IsLoopback -or $endpoint.UserInfo -or
            $endpoint.AbsolutePath -ne '/' -or $endpoint.Query -or $endpoint.Fragment) {
            throw 'SerialOllamaCancelFence requires HTTP loopback origins for both model endpoints.'
        }
    }
    $serverArgs += '--serial-ollama-cancel-fence'
}
if ($PandocRoot) {
    $serverArgs += @('--native-document-pandoc-root', (Resolve-Path -LiteralPath $PandocRoot).Path,
        '--native-document-analysis-container', $MineruAnalysisContainer)
}
if ($PopplerBin) {
    $serverArgs += @('--allow-source-page-recovery',
        '--pdfinfo-executable', (Resolve-Path -LiteralPath (Join-Path $PopplerBin 'pdfinfo.exe')).Path,
        '--pdftoppm-executable', (Resolve-Path -LiteralPath (Join-Path $PopplerBin 'pdftoppm.exe')).Path)
}
if ($NativeRenderContainer) {
    $serverArgs += @('--native-render-container', $NativeRenderContainer)
}
$hasCodex = $CodexWslDistro -and $CodexWslCli -and $CodexWslHome
if (($CodexWslDistro -or $CodexWslCli -or $CodexWslHome -or $EnablePublicLookup) -and -not $hasCodex) {
    throw 'Set all three CodexWslDistro, CodexWslCli and CodexWslHome values together.'
}
if ($hasCodex) {
    $serverArgs += @('--codex-wsl-distro', $CodexWslDistro, '--codex-wsl-cli', $CodexWslCli,
        '--codex-wsl-home', $CodexWslHome, '--rescue-navigation', '--direct-uploaded-images')
}
if ($EnablePublicLookup) {
    $serverArgs += '--enable-public-lookup'
}
if ($DryRun) {
    [ordered]@{ python = $pythonPath; arguments = $serverArgs } | ConvertTo-Json -Depth 3
    return
}

# Override import resolution only for this child, then restore the caller's shell.
$previousReading = $env:LOCALMM_LOCAL_IMAGE_READING
$previousBookmarks = $env:LOCALMM_STUDY_BOOKMARKS
$previousGivens = $env:LOCALMM_REVIEW_GIVENS
$previousPythonPath = $env:PYTHONPATH
$previousNoUserSite = $env:PYTHONNOUSERSITE
try {
    if ($LocalImageReading) { $env:LOCALMM_LOCAL_IMAGE_READING = '1' }
    if ($StudyBookmarks) { $env:LOCALMM_STUDY_BOOKMARKS = '1' }
    if ($IncludeLessonGivens) { $env:LOCALMM_REVIEW_GIVENS = '1' }
    $env:PYTHONPATH = Join-Path $repoRoot 'src'
    $env:PYTHONNOUSERSITE = '1'
    & $pythonPath @serverArgs
    if ($LASTEXITCODE -ne 0) { throw "LocalMM backend exited with code $LASTEXITCODE." }
}
finally {
    $env:LOCALMM_LOCAL_IMAGE_READING = $previousReading
    $env:LOCALMM_STUDY_BOOKMARKS = $previousBookmarks
    $env:LOCALMM_REVIEW_GIVENS = $previousGivens
    $env:PYTHONPATH = $previousPythonPath
    $env:PYTHONNOUSERSITE = $previousNoUserSite
}
