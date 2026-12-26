interface EmployeeAvatarProps {
  gender?: string
}

export default function EmployeeAvatar({ gender }: EmployeeAvatarProps) {
  const g = (gender || '').toLowerCase()
  const isFemale = g === 'female'
  const isMale = g === 'male'
  const bg = isFemale
    ? 'bg-pink-500/20 text-pink-300 border-pink-500/30'
    : isMale
      ? 'bg-sky-500/20 text-sky-300 border-sky-500/30'
      : 'bg-slate-700 text-slate-200 border-slate-600'

  return (
    <div
      className={`h-10 w-10 rounded-full border flex items-center justify-center shrink-0 ${bg}`}
      title={isFemale ? 'Female' : isMale ? 'Male' : 'Employee'}
    >
      {isFemale ? (
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8">
          <circle cx="12" cy="8" r="3.5" />
          <path d="M8 9.5C7 13 6 14 5.5 14.5M16 9.5c1 3.5 2 4.5 2.5 5" strokeLinecap="round" />
          <path d="M6.5 20a5.5 5.5 0 0 1 11 0" strokeLinecap="round" />
        </svg>
      ) : (
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8">
          <circle cx="12" cy="8" r="3.5" />
          <path d="M5.5 20a6.5 6.5 0 0 1 13 0" strokeLinecap="round" />
        </svg>
      )}
    </div>
  )
}