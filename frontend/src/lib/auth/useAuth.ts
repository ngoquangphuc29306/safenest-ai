// React adapter for the auth controller: one app-wide controller, subscribed with `useSyncExternalStore`.
// No React context: App.tsx is the single consumer and passes what each screen needs as props.
//
// Note: relative imports in `src/lib` carry the `.ts` extension so `frontend/tests` can run them with `node --test`.
import { useEffect, useSyncExternalStore } from 'react'
import { createAccountApi } from '../api/accountApi.ts'
import * as actions from './actions.ts'
import { createAuthController, type AuthController, type AuthState } from './authController.ts'
import * as session from './session.ts'

let controller: AuthController | null = null

function getAuthController(): AuthController {
  controller ??= createAuthController({
    session: { getAuthSnapshot: session.getAuthSnapshot, onAuthChange: session.onAuthChange, signOut: session.signOut },
    actions: { signIn: actions.signIn, signUp: actions.signUp, requestPasswordReset: actions.requestPasswordReset, updatePassword: actions.updatePassword },
    account: createAccountApi(session.getAccessToken),
  })
  return controller
}

export function useAuth(): { state: AuthState; controller: AuthController } {
  const current = getAuthController()
  useEffect(() => current.start(), [current])
  const state = useSyncExternalStore(current.subscribe, current.getState)
  return { state, controller: current }
}
