

# FRONTEND GUIDE — SAFENEST AI

**Version:** 1.0  
**Status:** MVP Baseline  
**Stack:** React + TypeScript

## 1. Purpose

This document establishes frontend implementation conventions for SAFENEST AI.

The frontend presents application state and collects user input. It does not determine authorization, approve business actions, or perform contract analysis.

The authoritative references are:

- `docs/product/PRD.md`
- `docs/product/BUSINESS_RULES.md`
- `docs/product/USER_FLOWS.md`
- `docs/api/API_CONTRACT.md`
- `docs/api/FRONTEND_API_INTEGRATION.md`
- `docs/architecture/DECISION_LOG.md`

## 2. Core principles

1. Use TypeScript and explicit data types for API responses.
2. Keep API access centralized.
3. Separate UI components from business orchestration.
4. Represent loading, empty, success, and error states explicitly.
5. Treat backend responses as the source of truth for protected operations.
6. Never expose server-side secrets in browser code.
7. Do not duplicate backend business rules as if frontend checks were security controls.
8. Make sensitive operations and AI limitations clear to users.

## 3. Recommended project structure

```text
frontend/
├── src/
│   ├── app/
│   │   ├── App.tsx
│   │   ├── router.tsx
│   │   └── providers/
│   ├── components/
│   │   ├── ui/
│   │   └── shared/
│   ├── features/
│   │   ├── auth/
│   │   ├── listings/
│   │   ├── landlord/
│   │   ├── verification/
│   │   ├── contract-review/
│   │   └── admin/
│   ├── pages/
│   ├── layouts/
│   ├── services/
│   │   └── api/
│   ├── hooks/
│   ├── types/
│   ├── utils/
│   └── styles/
├── public/
├── package.json
└── .env.example
```

This is a recommended structure. Do not create placeholder modules that have no implementation purpose.

### 3.1 Responsibilities

- `features/`: feature-specific UI and client-side orchestration.
- `components/ui/`: reusable visual primitives.
- `components/shared/`: application-wide shared components.
- `services/api/`: HTTP client, endpoint functions, and API error normalization.
- `types/`: shared TypeScript types where feature-local types are not more appropriate.
- `hooks/`: reusable React hooks.
- `layouts/`: common page layouts.
- `pages/`: route-level page composition.

Avoid putting all application logic into one large component or creating multiple competing API clients.

## 4. Routing and access control

Organize routes according to the actual product flows and `USER_FLOWS.md`.

Protected routes may redirect unauthenticated users to sign-in. Role-specific pages may be hidden or redirected for usability.

However:

- A route guard is not an authorization boundary.
- A user can manipulate browser state or call the API directly.
- The backend must independently enforce role, ownership, and permissions.
- The frontend must handle `401` and `403` responses even on protected pages.

Do not infer an administrator role from an email address hardcoded in frontend code.

## 5. Authentication and session handling

Use the approved Supabase Auth client for sign-in and session management.

- Do not ask users to paste access tokens into the interface.
- Obtain the current access token through the configured authentication integration.
- Attach the token to protected API requests as specified by `FRONTEND_API_INTEGRATION.md`.
- Handle expired or invalid sessions gracefully.
- Do not place privileged backend credentials in frontend environment variables.
- Never assume that a locally cached role or profile is sufficient proof of permission.

If the session expires, preserve a reasonable return path where appropriate, but do not expose protected data while redirecting.

## 6. API integration

All business-data requests must go through the centralized API client and FastAPI.

Do not directly query application tables from browser components as a substitute for backend business APIs.

Each API function should:

- Have a clear name and typed input.
- Return a typed response.
- Normalize errors consistently.
- Avoid embedding UI-specific behavior in the low-level HTTP client.
- Follow the exact request and response schema in `API_CONTRACT.md`.

Do not create a second undocumented endpoint contract in the frontend.

## 7. Forms and validation

- Use client-side validation to improve usability.
- Use backend validation as the authoritative enforcement.
- Display field-specific errors where the API provides them.
- Prevent accidental duplicate submissions while a request is pending.
- Preserve user input when a recoverable error occurs.
- Confirm destructive actions where appropriate.

Do not silently change user-entered financial values or assume missing cost information means zero.

## 8. Listing and moderation UI

### 8.1 Listing versions

The UI must distinguish:

- The currently approved public version.
- A newly submitted version awaiting moderation.
- A rejected version.
- A landlord-hidden listing.
- An administrator-blocked listing.

A pending edit must not make the previous approved version disappear merely because a new version was submitted.

Display the status returned by the backend; do not infer approval from the presence of a listing record.

### 8.2 Verification badges

The following states represent separate processes:

- `Đã xác minh danh tính`
- `Đã kiểm tra hồ sơ cho thuê`
- `Tin đăng đã được kiểm duyệt`

Display each badge only when the corresponding verification or moderation process is complete.

Do not merge the badges into one general “safe” or “verified” badge. Moderation and document review are not guarantees that a rental transaction is risk-free.

### 8.3 Rental cost disclosures

Display each cost using the status supplied by the backend:

- `specified`: a value is provided.
- `unknown`: the value is not known.
- `not_applicable`: the cost does not apply.

Never render `unknown` as `0`. Never invent an estimated amount unless the product explicitly labels it as an estimate and the backend provides it.

## 9. Contract review UI

The contract-review experience must communicate the asynchronous lifecycle clearly.

Possible review statuses:

- `queued`
- `processing`
- `completed`
- `needs_attention`
- `failed`
- `cancelled`

The interface must not treat a review as completed merely because the upload succeeded.

### 9.1 Upload states

Represent at least:

- No file selected.
- File selected and validated locally.
- Upload in progress.
- Upload accepted and review queued.
- Review processing.
- Review completed.
- Review requires attention.
- Upload or review failed.

Follow the documented maximum of 20 MiB and permitted PDF, JPEG, and PNG formats. The backend still validates actual file content.

### 9.2 AI report presentation

For each finding, preserve the distinctions between:

- The original clause or extracted evidence.
- The AI's interpretation.
- Severity or status, as defined by the AI schema.
- Supporting legal references.
- Questions or actions the user may consider.
- Extraction uncertainty or insufficient information.

Only display legal references supplied and validated by the backend. Do not invent legal articles or rewrite an uncertain result into a definitive legal conclusion.

Show the informational disclaimer defined by the product and AI interface contract. Do not present the output as a substitute for advice from a qualified legal professional.

### 9.3 Polling

After review creation returns an accepted response:

1. Store the returned review/job identifiers as specified by the API contract.
2. Poll the documented status endpoint.
3. Stop polling when the lifecycle reaches a terminal state.
4. Apply a reasonable polling interval and backoff.
5. Stop unnecessary polling when the user leaves the relevant screen.
6. Allow the user to revisit review history without starting a duplicate analysis.

Do not create a new review each time a polling request fails.

## 10. Contract deletion UI

When a deletion request is accepted:

- Immediately treat the contract as inaccessible in the UI.
- Display the deletion status using the documented deletion-status endpoint.
- Handle `accepted`, `processing`, `completed`, `failed`, and `retention_exception`.
- Do not offer cancellation through the MVP UI after acceptance.
- Do not claim that deletion is complete until the backend confirms completion.
- Explain a failure or retention exception without exposing internal storage details.

The backend remains responsible for deleting original files and derived artifacts.

## 11. UI state and error handling

For every data-driven page, define:

- Initial/loading state.
- Successful state.
- Empty state.
- Recoverable error state.
- Permission-denied state.
- Session-expired state where relevant.

Use consistent error messages and retry behavior. A retry must respect idempotency rules for mutations.

Do not display raw server stack traces or database errors.

## 12. Accessibility and responsive behavior

- Use semantic HTML elements and labels.
- Ensure forms can be used with keyboard navigation.
- Provide visible focus indicators.
- Associate validation errors with their fields.
- Do not use color as the only indication of status.
- Ensure badges and status labels remain understandable without color.
- Support mobile-width screens even if the MVP is delivered as a responsive web application.

Exact design tokens, page layouts, and component-level specifications should be maintained in `docs/frontend/UI_UX_SPEC.md` when that document is added.

## 13. Testing

At minimum, cover:

- Authentication and protected-route behavior.
- Session expiry and API error handling.
- Listing loading, empty, and error states.
- Separate verification badges.
- Pending listing edits while an approved version remains public.
- Upload validation and duplicate-submit prevention.
- Review polling and terminal states.
- Correct display of unknown costs.
- AI report evidence and disclaimer.
- Deletion status and restricted access after deletion is accepted.
- Responsive layouts and important form interactions.

Use mocked API responses for deterministic component tests. Add integration or end-to-end tests for critical user journeys.

## 14. Definition of done

A frontend task is complete when:

- It follows the documented user flow and API contract.
- Loading, empty, success, and error states are implemented.
- It does not expose secrets or assume client-side authorization is sufficient.
- Sensitive content is not displayed after access is denied or deletion is accepted.
- AI evidence, uncertainty, and disclaimers are preserved.
- Relevant tests pass.
- UI and API changes are documented where necessary.

