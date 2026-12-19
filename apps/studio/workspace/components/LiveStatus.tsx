import "./live-status.css";

interface LiveStatusProps {
  text: string;
  busy?: boolean;
  error?: boolean;
  className?: string;
  id?: string;
}

export function LiveStatus({
  text,
  busy = false,
  error = false,
  className = "",
  id,
}: LiveStatusProps) {
  return (
    <p
      id={id}
      className={`live-status ${className}`}
      role={error ? "alert" : "status"}
      aria-live="polite"
    >
      <span
        className={`live-status-dot${busy ? " blinking" : ""}`}
        aria-hidden="true"
      />
      <span>{text}</span>
    </p>
  );
}
