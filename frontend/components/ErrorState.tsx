export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }): JSX.Element {
  return (
    <div role="alert" className="rounded-lg border border-bad bg-bad-soft px-4 py-3 text-sm text-bad">
      <div className="font-semibold">Something went wrong</div>
      <div className="mt-1 font-mono text-xs">{message}</div>
      {onRetry && (
        <button type="button" onClick={onRetry} className="mt-2 min-h-[40px] rounded border border-bad px-4 text-sm focus-ring">
          Retry
        </button>
      )}
    </div>
  );
}
