import type { AuthUser } from './api'

export type QuickActionIcon =
  | 'ticket'
  | 'calendar-check'
  | 'calendar-plus'
  | 'receipt'
  | 'file-text'
  | 'shield-check'
  | 'user-plus'
  | 'user-minus'

export interface QuickAction {
  label: string
  prompt: string
  icon: QuickActionIcon
}

export function getQuickActionsForUser(user: AuthUser): QuickAction[] {
  const isAdmin = Boolean(user.is_admin)
  const dept = (user.department || '').trim().toUpperCase()
  const role = (user.role_title || '').toLowerCase()
  const isHr = dept === 'HR'
  const isManager =
    isAdmin || /manager|lead|head|director|ceo|vp|chief/i.test(role)

  const common: QuickAction[] = [
    {
      label: 'My Tickets',
      prompt: 'Show all tickets assigned to me or created by me.',
      icon: 'ticket',
    },
    {
      label: 'Leave Balance',
      prompt: 'Check my leave balance for 2027.',
      icon: 'calendar-check',
    },
    {
      label: 'Apply Leave',
      prompt: 'I want to apply for leave.',
      icon: 'calendar-plus',
    },
    {
      label: 'Claim Expense',
      prompt: 'I want to submit an expense reimbursement claim.',
      icon: 'receipt',
    },
    {
      label: 'HR Letter',
      prompt: 'I need an Employment Verification letter.',
      icon: 'file-text',
    },
  ]

  const managerActions: QuickAction[] = isManager
    ? [
        {
          label: 'Pending Approvals',
          prompt: 'Show all pending approvals waiting for my decision.',
          icon: 'shield-check',
        },
      ]
    : []

  const hrActions: QuickAction[] =
    isHr || isAdmin
      ? [
          {
            label: 'Start Onboarding',
            prompt: 'Start onboarding for an employee.',
            icon: 'user-plus',
          },
          {
            label: 'Start Offboarding',
            prompt: 'Start offboarding for an employee.',
            icon: 'user-minus',
          },
        ]
      : []

  return [...common, ...managerActions, ...hrActions]
}