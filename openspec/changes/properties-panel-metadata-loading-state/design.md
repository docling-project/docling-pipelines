# Design

## Context

See the [proposal](proposal.md) for the behavioral contract.

### Current state

`Canvas.tsx` currently fetches operator metadata once on mount through `getOperatorMetadata`
and keeps it in the `operators` slice. The properties panels currently read `operatorMetadata`
through `controller.getAppData()`. If the request is still in flight, `operatorMetadata` is `{}`
and metadata-driven fields (for example the Ingest Source provider list) render with no options.
When the response arrives, the fields receive their options. Nothing indicates the loading state in between,
and a failed fetch leaves the fields empty permanently.

Three facts about the current code shape the design:

- `getOperatorMetadata` in `operator-actions.ts` catches and logs every error and never
  throws, so a failure leaves the store identical to a still loading state (`metadata = {}`,
  `error = null`).
- The `operators` slice has `loading` and `error` for the metadata fetch lifecycle, and
  `setError` clears `loading`. The metadata action does not use them.
- The slice exports six selectors, all named `getX`. `getOperatorMetadata` is also the name of
  the API action in `operator-actions.ts`, and `Canvas.tsx` disambiguates them with import
  aliases.

### Planned change

The implementation will be delivered in two PRs, in this order.

PR 1, a single source of operator metadata (no user-visible change):
- All operator selectors are consolidated into `operatorsSelectors.ts` under `selectX` names (see
  Decisions), removing legacy selector declarations from `operatorsSlice.ts`. The API action in `operator-actions.ts` keeps the name `getOperatorMetadata`.
- Any usage of operator metadata in the properties panel components, including
  `CommonPropertiesPanel` and the custom panels, will read it from the slice instead of
  `controller.getAppData()`, so there is a single source of truth for the loading state,
  the error state, and the form options.

PR 2, loading and error state (depends on PR 1):
- The metadata action will clear the previous error and set `loading` and `error` on the
  `operators` slice.
- `CommonPropertiesPanel` will read the metadata and `loading` from the slice and render a
  loading, error, or form state in the Configuration tab. Operators whose panel does not
  depend on operator metadata skip this check and render their panel as they do now.

`Canvas.tsx` keeps its user-visible behavior in both PRs (metadata fetch, node defaults, panel
opening). Its only edits in PR 1 are wiring changes: the import of the renamed selector, the removal of the unused `appData.operatorMetadata` entry, the application
Redux Provider around `CommonPropertiesWrapper`, and type-only React import changes required by ESLint.

## Component Hierarchy

Planned structure:

```
CommonPropertiesPanel                  ← will read operators slice (metadata, loading) via selectors
└── Configuration tab
    ├── placeholder                    ← shows when no panel is registered for the operator
    ├── InlineLoading                  ← will show while metadata is pending; status text
    ├── InlineNotification kind=error  ← will show when the metadata is unavailable
    └── operator-specific form         ← will show when metadata is available, or at once for an
        (custom panel)                    operator that does not depend on it; panels that depend
                                          on it will read it from the operators slice
```

The four branches will be mutually exclusive. The loading and error branches apply only to an
operator whose panel depends on operator metadata. The Input and Output tabs will not change.
`Canvas.tsx` is not part of this hierarchy.

The branch is derived by `getConfigurationPanelState` in `panelState.ts`, which both
`CommonPropertiesPanel` and `CommonPropertiesWrapper` call. `OPERATOR_PANEL_MAP` lives in
`operatorPanelMap.ts`, so `panelState.ts` and the panel share one source of registered panels.

No new SCSS modules are expected. The Carbon `InlineLoading` and `InlineNotification` components will
supply spacing and color through tokens. Any wrapper spacing will use `$spacing-*` tokens,
with no hex or px literals.

## User Interaction and State

| Trigger | Current behavior | Planned behavior |
|---|---|---|
| Canvas mounts with empty metadata | An effect calls `getOperatorMetadata(dispatch)`. No properties panel loading state is set. | The same effect stays. Before the `try` block, the action will dispatch `clearError()` and `setLoading(true)`, so an error left by an earlier failed fetch is not paired with `loading=true`. `CommonPropertiesPanel` will show the loading state while the request is in flight, for an operator whose panel depends on operator metadata. |
| Request succeeds | The action dispatches `setOperatorMetadata`, which sets `metadata`, `loading=false`, `error=null`. | No change to the action. `CommonPropertiesPanel` will re-render and show the form. |
| Request succeeds with no attributes for the selected node's operator (an empty map, a map without that operator, or an empty entry for it) | Same dispatch. The panel renders a form with no options. | No change to the action. For an operator whose panel depends on operator metadata, `CommonPropertiesPanel` will show the error state. |
| Request fails | The action logs the error. The store is unchanged. | The action will dispatch `setError` with an error code, which sets `error` and `loading=false`. For an operator whose panel depends on operator metadata, `CommonPropertiesPanel` will re-render and show the error state with the intl message for that code. |
| User opens a node (double-click or node context menu) | Canvas `openWithParamDef` opens the panel. | No change to Canvas. `CommonPropertiesPanel` will mount and show loading state, error, or form from the current slice state. An operator whose panel does not depend on operator metadata will show its form in every slice state. |

## Decisions

### Deliver the single source of truth before the loading and error state

PR 1 (Redux as the single source of metadata) will merge before PR 2 (loading and error
state). If PR 2 merged first, `CommonPropertiesPanel` would follow the Redux slice and swap
the loading state for the form as soon as the slice flips to loaded, while the custom panels
would still read `controller.getAppData()`. If `appData` were stale at that moment, the form
would appear with empty options and no loading indicator, which is worse than the current
behavior because the UI would signal that it is ready. Merging PR 1 first means each PR is
correct when merged on its own, and PR 1 changes nothing the user can see. PR 2 should be
raised right after PR 1.

### Redux is the single source of operator metadata for the properties panel

Any usage of operator metadata in the properties panel components, including
`CommonPropertiesPanel` and the custom panels, will use the `operators` slice with
`useAppSelector` and the renamed `selectX` selectors of the slice. No properties panel component
will read `operatorMetadata` through `controller.getAppData()`. Other data that Canvas
places in `appData`, such as `nodeId`, `pipelineFlow`, and `nodeFeatureMap`, will still be
read from `appData`. Canvas will not pass loading or error state through `appData`. This
will keep the user-visible Canvas behavior unchanged. An open panel will re-render on every transition (pending to
loaded, pending to failed) through the Redux usage, with no extra update to
`propertiesInfo`. It will also leave `parameterDef` untouched, so Elyra will not re-run
`setForm` or reset UI state.

The loading and error state depends on the Redux store, so reading the form options from a
second source could show a form with empty options at the moment the slice flips to loaded.

### Consolidate all selectors in operatorsSelectors.ts with selectX naming

`getOperatorMetadata` names both the API action in `operator-actions.ts` and the legacy selector in `operatorsSlice.ts`. In PR 1, all operator selectors are consolidated into
`frontend/src/selectors/operatorsSelectors.ts` under the canonical `selectX` naming convention, and removed from `operatorsSlice.ts` to match the architecture of all other Redux slices:

| Legacy name in slice | Canonical name in selectors |
|---|---|
| `getOperatorMetadata` | `selectOperatorMetadata` |
| `getOperatorsLoading` | `selectOperatorsLoading` |
| `getOperatorsError` | `selectOperatorsError` |
| `getNodeFeatures` | `selectNodeFeatures` |
| `getFeaturesLoading` | `selectFeaturesLoading` |
| `getNodeFeaturesForNode` | `selectNodeFeaturesForNode` |

`selectOperatorMetadata` is imported directly from `@/selectors`, removing the import alias from `Canvas.tsx`. The API action keeps its name.

### Spec delta modifies four existing requirements

The delta uses `ADDED Requirements` for the loading and error state, which have no canonical
equivalent. It also uses `MODIFIED Requirements` for four canonical requirements whose
current wording would contradict the new behavior once archived:

- `Three-tab structure`: the "Configuration tab is default" scenario currently says the
  operator-specific form is visible when the panel opens. That is no longer true for an
  operator whose panel depends on operator metadata while the metadata is pending or failed.
- `Operator-specific configuration panel`: currently says the Configuration tab always renders
  the operator-specific form. For an operator whose panel depends on operator metadata, it will
  render the form once the metadata is available. It gains a scenario for operators that do not
  depend on operator metadata, which render their form regardless.
- `General operator configuration lifecycle`: step 1 currently reads metadata from controller
  `appData`. It will read operator metadata from the Redux `operators` slice with a new
  scenario for it.
- `Save button disabled when required params are missing`: currently says the panel calls
  `setSaveButtonDisable`. The wrapper owns it, and Save is also disabled in the loading and
  error states.

### Operators that do not depend on operator metadata

The loading and error checks apply only to operators whose panel depends on operator metadata.
A panel does not depend on it when it never reads `operatorMetadata`. Currently the panels of
`branching`, `merge`, `ededup`, and `doc_quality` do not read it.

`panelState.ts` keeps an explicit set of these operators (`METADATA_INDEPENDENT_OPERATORS`),
with a comment that an operator whose panel reads operator metadata must not be added to it.

### State derivation

The Configuration tab will derive its branch from `loading` and from whether `metadata` has
attributes for the operator of the selected node ("populated"). `error` does not select the
branch. The endpoint returns the metadata of all operators at once, so the panel checks only
the entry of its own node. A map that is `{}`, that lacks this operator, or whose entry for it
has no attributes, is "empty".

| `metadata` for the node's operator | `loading` | `error` | Branch | Case |
|---|---|---|---|---|
| populated | any | any | Operator-specific form | Normal case. |
| empty | true | any | Loading state | The request is in flight. |
| empty | false | non-null | Error state | The request failed. |
| empty | false | null | Error state | Edge case: the request succeeded but the metadata has no attributes for the node's operator. The message of the default code is shown. |

Two checks run in this order. If the metadata is populated, the form is shown. Otherwise, if
`loading` is true, the loading state is shown. Anything else is the error state, so it is the
fallthrough and not a check of its own. The populated check runs first so that an error can
never hide a form that already has its data.

These checks run only for an operator that has a registered panel and depends on operator
metadata. `getConfigurationPanelState` first checks for a registered panel
(`hasRegisteredPanel`, which reads `OPERATOR_PANEL_MAP`). An operator with no registered panel
shows the placeholder whatever the metadata is. An operator in the set of operators that do not
depend on operator metadata shows its form whatever the metadata is.

`loading` can be relied on because `getOperatorMetadata` is called only from `Canvas.tsx`,
which mounts before a user can open a panel, and because the action dispatches
`setLoading(true)` before the request while `setOperatorMetadata` and `setError` both clear it.

### Clear the previous error when the fetch starts

The `operators` slice outlives the Canvas page, and `setLoading(true)` does not clear `error`.
After a failed fetch, a later Canvas mount would start a new request with the old error still
in the store. The fetch action will therefore dispatch `clearError()` together with
`setLoading(true)` before the request, so `loading=true` is never paired with an earlier error.
The panel does not depend on this, because it checks `loading` before the error state. It is
done in the action and not on panel mount. A panel that mounts again while Canvas stays
mounted starts no new request, so a failed fetch must keep showing its error there.

### Save gating

`CommonPropertiesWrapper` is the only place that sets the Save button state, so two callers
cannot override each other. It derives the panel state with `getConfigurationPanelState` and
re-evaluates on `controllerHandler`, on `propertyListener`, and when the metadata or `loading`
changes. In order:

1. Read-only state due to permission-based restrictions: Save is disabled.
2. Loading or error state: Save is disabled, because the form is not rendered and has nothing
   to evaluate.
3. Any other state: `shouldDisableSave` (required fields and value validators) decides.

The placeholder state and operators that do not depend on operator metadata are not
force-disabled by the metadata state. They keep their behavior from before this change.

### Error code and intl message

The fetch action will store an error code in `error`, not the raw Axios error and not a
user-facing string. The component reads the code and shows the matching message, defined with
`defineMessages()` and rendered with `intl.formatMessage`. This keeps status codes and backend
text out of the UI, and keeps user-facing text out of the store, so it is translated in the
component. The raw error will continue to go to `logUtil.error`, as it currently does.

The `error` field of the `operators` slice is a string, so a code needs no change to its type.
The action defines the code `OPERATOR_METADATA_FETCH_FAILED`, and the panel maps it to its message with
`errorMessagesByCode` and `getErrorMessageForCode` in `CommonPropertiesPanel.messages.ts`. The
action does not read the BFF response body. The BFF returns an HTTP status and
`{ "error": <fallback message> }` (see `frontend/bff-proxy`), and that text is never shown to the
user. The code is expected to be aligned with the error handling mechanism being added across
the UI.

The error state can also be reached with `error` null, when the request succeeded but the
metadata has no attributes for the node's operator. There is no code to read in that case, so
the panel will show the message of a default code. The error state therefore shows an intl
message in every case it can be reached.

### Keeping the no-throw behavior

Currently, the comment in `getOperatorMetadata` explains that rethrowing caused a remount
loop through React's global error handler. The planned failure handling will therefore
report the failure through `setError` and will not throw.

### Internationalization

The new user-facing strings will be defined with `defineMessages()` and
rendered with `intl.formatMessage`, as required by the canonical `frontend/i18n` spec.

## Risks and Trade-offs

- **A failed fetch will leave properties panels that depend on operator metadata unusable
  until the Canvas page mounts again:** Accepted because retry is out of scope. The error
  message will tell the user the configuration could not be loaded. Panels that do not depend
  on operator metadata, such as Branching and Merging, stay usable.
- **The set of operators that do not depend on operator metadata can drift:** If a panel in
  the set later starts reading operator metadata, it would render a form with empty options
  during loading. A test for each operator in the set will render it
  with empty metadata and check that its form is shown.
- **The loading state depends on `setLoading(true)` running before the request is issued:**
  Otherwise a panel opened in that window would show the error state for a request that is in
  flight. It will be dispatched synchronously before the `try` block, and covered by a test in
  `operator-actions.test.ts`.
- **No retry while Canvas stays mounted:** `metadataFetchedRef` in Canvas is a per-mount
  `useRef` that currently exists and will not change. After a failure, the fetch is not
  attempted again until Canvas mounts again with no metadata loaded.
- **The no-throw behavior is what prevents a request loop:** `getOperatorMetadata`
  currently absorbs errors because a rethrown error would reach React's global error
  handler in development, remount Canvas, reset `metadataFetchedRef`, and fetch again in an
  endless loop. The planned `setError` dispatch must stay inside the existing `catch` and
  must not rethrow.
- **Wider change surface in PR 1:** Currently, `CommonPropertiesPanel` and custom panels
  read `operatorMetadata` through `controller.getAppData()`. All of them will change to
  use the Redux store, and so will the affected unit test files under
  `frontend/tests/unit/components/PropertiesPanel/`. The change per panel is the same single
  read, and each panel keeps its existing behavior. This will be verified by the existing
  panel tests passing after they supply metadata through the store, and by a manual check
  that an open panel still receives its options when the response arrives.
- **Nodes dropped before the metadata arrives still get no defaults:** `applyNodeDefaults`
  currently skips a node when `operatorMetadata` has no attributes for its operator, and
  nothing retries. The loading state hides the form while the request is in flight, but it
  does not write defaults. This is out of scope because fixing it changes Canvas behavior
  (see the non-goals in the proposal).
- **First use of Redux in the properties panel components:** Elyra wraps `rightFlyoutContent`
  (`CommonCanvas`) and the custom panels (`CommonProperties`) in its own react-redux Providers,
  each shadowing our application store. `Canvas.tsx` therefore re-provides the application store
  around `CommonPropertiesWrapper`, and `CommonPropertiesPanelWrapper.renderPanel()` does the
  same for the custom panels. Both Providers are required.
