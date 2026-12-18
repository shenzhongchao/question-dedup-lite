import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { CheckCircle2, AlertTriangle, XCircle, Info, X } from "lucide-react";

export type ToastKind = "success" | "info" | "warning" | "error";

export interface ToastItem {
  id: number;
  kind: ToastKind;
  message: string;
  actionLabel?: string;
  onAction?: () => void;
}

interface ToastContextValue {
  pushToast: (
    message: string,
    opts?: { kind?: ToastKind; actionLabel?: string; onAction?: () => void; durationMs?: number }
  ) => void;
}

const ToastContext = createContext<ToastContextValue>({
  pushToast: () => {},
});

let nextToastId = 1;

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);

  const dismiss = useCallback((id: number) => {
    setItems((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const pushToast = useCallback(
    (
      message: string,
      opts?: { kind?: ToastKind; actionLabel?: string; onAction?: () => void; durationMs?: number }
    ) => {
      const id = nextToastId++;
      const kind = opts?.kind ?? "success";
      setItems((prev) => [
        ...prev.slice(-3),
        { id, kind, message, actionLabel: opts?.actionLabel, onAction: opts?.onAction },
      ]);
      const duration = opts?.durationMs ?? 3800;
      if (duration > 0) {
        window.setTimeout(() => dismiss(id), duration);
      }
    },
    [dismiss]
  );

  return (
    <ToastContext.Provider value={{ pushToast }}>
      {children}
      <div className="toast-viewport" aria-live="polite">
        {items.map((t) => {
          const Icon =
            t.kind === "success"
              ? CheckCircle2
              : t.kind === "warning"
                ? AlertTriangle
                : t.kind === "error"
                  ? XCircle
                  : Info;
          return (
            <div key={t.id} className={`toast-item toast-${t.kind}`}>
              <Icon size={16} className="toast-icon" />
              <span className="toast-msg">{t.message}</span>
              {t.actionLabel && t.onAction && (
                <button
                  type="button"
                  className="toast-action"
                  onClick={() => {
                    t.onAction?.();
                    dismiss(t.id);
                  }}
                >
                  {t.actionLabel}
                </button>
              )}
              <button
                type="button"
                className="toast-close"
                aria-label="关闭提示"
                onClick={() => dismiss(t.id)}
              >
                <X size={14} />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast() {
  return useContext(ToastContext);
}
