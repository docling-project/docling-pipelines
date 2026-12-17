# Tasks

The implementation will be delivered in two PRs in this order: PR 1 unifies the source of
operator metadata with no user-visible change, and PR 2 adds the loading and error state and
must merge after PR 1.

## 1. PR 1: Redux as the single source of operator metadata

- [x] 1.0 Consolidate all operator selectors in `frontend/src/selectors/operatorsSelectors.ts`
  under canonical `selectX` names (the list is in `design.md`), remove legacy selector
  declarations from `frontend/src/slices/operatorsSlice.ts` (keeping its reducer order as on
  `main`), and update every import, including `Canvas.tsx`. Keep the API action
  `getOperatorMetadata` in `operator-actions.ts` as it is. Remove the legacy delivery of operator
  metadata through `appData`: the `operatorMetadata` entry that `Canvas.tsx` places in `appData`
  (and its dependency in the node-open callback), the `operatorMetadata` prop of
  `CommonPropertiesWrapper` (which now reads it with `selectOperatorMetadata`),
  `ElyraAppData.operatorMetadata` in `types/elyra.ts`, and the `appData` reference in the JSDoc of
  `operator-actions.ts`. Wrap `CommonPropertiesWrapper` in our application Redux Provider in
  `Canvas.tsx`, since Elyra's own Provider shadows the application store there (the Provider in
  `CommonPropertiesPanelWrapper` stays for the custom panels). Keep the type-only React import
  changes in `Canvas.tsx` that ESLint requires. Verify with a search that no old selector name and no `appData.operatorMetadata`
  reference is still used, and that the tests of the selectors pass.
- [x] 1.1 In `CommonPropertiesPanel`, read the operator metadata from the
  `operators` slice with `useAppSelector` and `selectOperatorMetadata`
  instead of `controller.getAppData()`. This feeds the required-field evaluation that
  controls the Save button when the panel is not in read-only state due to permission-based
  restrictions. Verify the Save button scenarios in the `CommonPropertiesPanel`
  tests still pass.
- [x] 1.2 Make any usage of operator metadata in the custom panels under
  `CustomPanels/` read it from the `operators` slice with `selectOperatorMetadata` instead of
  `controller.getAppData()`.
  Update the doc comments that describe the old source. Data in `appData` other than the
  operator metadata, such as `nodeId`, `pipelineFlow`, and `nodeFeatureMap`, stays on
  `appData`. Verify that nothing under
  `frontend/src/components/PropertiesPanel` reads `operatorMetadata` through `getAppData`.
- [x] 1.3 Update the affected unit test files under
  `frontend/tests/unit/components/PropertiesPanel/` so they supply the operator metadata
  through the Redux store, using `renderWithProviders`. Verify all of them pass.
- [x] 1.4 Verify that an open panel still receives its options after the metadata
  arrives, now through the Redux store: restart the server, open an Ingest properties panel
  before the metadata arrives, and verify the provider list is populated once the response
  arrives.
- [x] 1.5 Run `npm run lint` and `npm run test:coverage` in `frontend/` and verify
  all unit tests pass. Run `npm run build` and verify a successful build.

## 2. PR 2: Loading and error state (after PR 1)

- [ ] 2.1 In `getOperatorMetadata` (`frontend/src/services/api/actions/operator-actions.ts`),
  dispatch `clearError()` and `setLoading(true)` as the first statements, before the `try`
  block, and dispatch `setError` with an error code on failure, not the raw Axios error and
  not a user-facing string. Align the code with the centralised error handling mechanism
  that is added across the UI. Keep the no-throw behavior
  and keep logging the raw error with `logUtil.error`. Update the JSDoc of the action: remove
  the `@throws` tag, since the action logs and absorbs errors and does not rethrow, remove the
  statement that the metadata is passed to the panels via `appData.operatorMetadata`, and
  describe the new `loading` and `error` dispatches. Verify with success, failure, and
  remount after failure cases in `operator-actions.test.ts`. In the remount case, a previous
  error is cleared when the new request starts, and `loading` is true before the request
  resolves.
- [ ] 2.2 Add the loading and error strings with `defineMessages()`, following the canonical
  `frontend/i18n` spec, including the message for each error code and for the default code.
  Verify the new ids appear in `messages_en.json` and none were added by hand.
- [ ] 2.3 In `CommonPropertiesPanel`, read the loading flag from the `operators` slice
  with `useAppSelector` and `selectOperatorsLoading`, in addition to the metadata from task 1.1.
  Add `getConfigurationPanelState` in `panelState.ts` to derive the branch. Move
  `OPERATOR_PANEL_MAP` to `operatorPanelMap.ts` with `hasRegisteredPanel`, which
  `getConfigurationPanelState` checks first, so an operator with no registered panel still
  shows the placeholder. Add `METADATA_INDEPENDENT_OPERATORS` (`branching`, `merge`, `ededup`,
  `doc_quality`) in `panelState.ts`, with a comment that a panel that reads operator metadata
  must not be added. For these operators, render the form whatever the metadata and `loading`
  are. For any other operator with a registered panel, show the form if the metadata has
  attributes for the node's operator, otherwise the loading state if `loading` is true,
  otherwise the error state.
  Render `InlineLoading` or `InlineNotification kind="error"` in the Configuration tab in
  place of the form. In the error state, read the error code with `selectOperatorsError` and
  show its intl message, or the message of the default code when `error` is null. Verify the
  loading, error, already loaded, remount after failure, missing
  operator entry, and empty entry scenarios, that an unknown operator still shows the
  placeholder, and that each operator in the set renders its form with empty metadata, while
  loading and after a failure, in the `CommonPropertiesPanel` tests, using
  `renderWithProviders`.
- [ ] 2.4 Verify that an open panel moves from the loading state to the
  form, and from the loading state to the error state, when the slice changes.
- [ ] 2.5 In `CommonPropertiesWrapper`, disable Save while the loading or error state is
  shown (using `getConfigurationPanelState`), and re-evaluate required fields when the form
  renders. Remove the Save logic from `CommonPropertiesPanel`. Verify Save is disabled in both
  states, that the saved parameters of an existing node are unchanged, that Save is not
  disabled by the metadata state for an operator in the set from task 2.3 or for an operator
  with no registered panel, and that form controls, display name editing, and the Save button
  remain disabled or read-only when the properties panel is in read-only state due to
  permission-based restrictions.
- [ ] 2.6 Verify the accessibility scenarios: the loading indicator exposes a
  status message and the error is announced as an alert.
- [ ] 2.7 Run `npm run lint` and `npm run test:coverage` in `frontend/` and verify
  all unit tests pass. Run `npm run build` and verify a successful build.
- [ ] 2.8 Reproduce the original issue manually: restart the server and open an
  Ingest properties panel before the metadata arrives. Verify the loading state is shown and
  is then replaced by the populated provider list. Also open a Branching panel in the same
  window and verify it renders at once.

## 3. Spec validation and archiving

- [ ] 3.1 Run `openspec validate properties-panel-metadata-loading-state --strict`
  and resolve any failures in the spec artifacts.
- [ ] 3.2 Run `openspec archive properties-panel-metadata-loading-state` after the
  implementation of both PR 1 and PR 2 is complete (all tasks in sections 1 and 2 are done) to
  merge the spec delta into `openspec/specs/frontend/properties-panel/spec.md` and move this
  change to `openspec/changes/archive/`. Until then, the change stays in
  `openspec/changes/` and the implementation of PRs 1 and 2 proceeds against this change's spec
  delta. Verify the canonical spec contains both new requirements and the
  four modified requirements (`Three-tab structure`, `Operator-specific configuration
  panel`, `General operator configuration lifecycle`, `Save button disabled when required
  params are missing`), each with all of its scenarios.
