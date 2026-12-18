export function LogoMark({ className = 'h-8 w-8' }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 36 36"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      <rect width="36" height="36" rx="9" fill="#E5F1E9" />
      <rect x="0.75" y="0.75" width="34.5" height="34.5" rx="8.25" stroke="#CFE3D6" strokeWidth="1.5" />
      <path
        d="M10 18H16.5M16.5 18L21.5 12.5H26M16.5 18L21.5 23.5H26"
        stroke="#397B61"
        strokeWidth="2.1"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="10" cy="18" r="2.4" fill="#397B61" />
      <circle cx="26" cy="12.5" r="2.2" fill="#6D9D82" />
      <circle cx="26" cy="23.5" r="2.2" fill="#397B61" />
    </svg>
  );
}
