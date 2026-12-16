/**
 * Encapsulates Elyra's CommonProperties component and its associated callbacks,
 * validation listeners, and properties configuration.
 */

import { useCallback, useEffect, useRef, type JSX } from 'react';
import {
  type CanvasController,
  type CommonPropertiesController,
  type CommonPropertiesProps,
  CommonProperties,
} from '@elyra/canvas';
import CommonPropertiesPanelWrapper from './CommonPropertiesPanelWrapper';
import { shouldDisableSave } from './saveValidation';
import {
  ConfigurationPanelState,
  getConfigurationPanelState,
} from './panelState';
import { useAppSelector } from '@/hooks';
import { selectOperatorMetadata, selectOperatorsLoading } from '@/selectors';
import type { OperatorFeature } from '@/types';

// Correcting Elyra's typing for getPropertyValues as it does not internally type `options` as optional
type PropertiesController = Omit<CommonPropertiesController, 'getPropertyValues'> & {
  getPropertyValues?(options?: {
    filterHiddenDisabled?: boolean;
    filterHiddenControls?: boolean;
    applyProperties?: boolean;
  }): unknown;
};

export interface CommonPropertiesWrapperProps {
  propertiesInfo: Record<string, unknown>;
  canvasController: CanvasController;
  selectedOperator: string;
  setIsDirty: (dirty: boolean) => void;
  onClose: () => void;
  readOnly?: boolean;
}

export function CommonPropertiesWrapper({
  propertiesInfo,
  canvasController,
  selectedOperator,
  setIsDirty,
  onClose,
  readOnly = false,
}: CommonPropertiesWrapperProps): JSX.Element {
  const controllerRef = useRef<PropertiesController | null>(null);
  const operatorMetadata = useAppSelector(selectOperatorMetadata);
  const operatorsLoading = useAppSelector(selectOperatorsLoading);

  const updateSaveButton = useCallback(
    (controller: PropertiesController | null): void => {
      if (!controller) {
        return;
      }

      if (readOnly) {
        controller.setSaveButtonDisable?.(true);
        return;
      }

      const attrs: Record<string, OperatorFeature> =
        selectedOperator ? (operatorMetadata[selectedOperator]?.attributes ?? {}) : {};
      const hasPopulatedAttributes = Object.keys(attrs).length > 0;

      const panelState = getConfigurationPanelState({
        operatorName: selectedOperator,
        hasPopulatedAttributes,
        isLoading: operatorsLoading,
      });

      if (
        panelState === ConfigurationPanelState.LOADING ||
        panelState === ConfigurationPanelState.ERROR ||
        panelState === ConfigurationPanelState.PLACEHOLDER
      ) {
        controller.setSaveButtonDisable?.(true);
        return;
      }

      const propertyValues = (controller.getPropertyValues?.() ?? {}) as Record<string, unknown>;
      const shouldDisable = shouldDisableSave(selectedOperator, attrs, propertyValues);

      controller.setSaveButtonDisable?.(shouldDisable);
    },
    [selectedOperator, operatorMetadata, operatorsLoading, readOnly]
  );

  const handleControllerHandler = useCallback(
    (propertiesController: CommonPropertiesController) => {
      controllerRef.current = propertiesController;
      updateSaveButton(propertiesController);
    },
    [updateSaveButton]
  );

  const handleApplyPropertyChanges = useCallback(
    (propertySet: Record<string, unknown>, appData?: Record<string, unknown>) => {
      if (readOnly) {
        return;
      }
      const nodeId = (appData as { nodeId?: string } | undefined)?.nodeId;
      if (!nodeId || !canvasController) {
        return;
      }

      // Use setNodeParameters (targeted parameter update) rather than the broader
      // setNodeProperties(). The TS declaration is typed as array but the JS impl
      // dispatches the value as-is; a plain object works here.
      canvasController.setNodeParameters(
        nodeId,
        propertySet as unknown as Array<Record<string, unknown>>
      );

      setIsDirty(true);
    },
    [canvasController, setIsDirty, readOnly]
  );

  const handleClosePropertiesDialog = useCallback(() => {
    controllerRef.current = null;
    onClose();
  }, [onClose]);

  const handlePropertyListener = useCallback(
    (_data: unknown): void => {
      updateSaveButton(controllerRef.current);
    },
    [updateSaveButton]
  );

  useEffect(() => {
    updateSaveButton(controllerRef.current);
  }, [updateSaveButton]);

  return (
    <CommonProperties
      propertiesInfo={propertiesInfo as CommonPropertiesProps['propertiesInfo']}
      propertiesConfig={{ containerType: 'Custom', rightFlyout: true, applyPropertiesWithoutEdit: true }}
      customPanels={[CommonPropertiesPanelWrapper]}
      callbacks={{
        applyPropertyChanges: handleApplyPropertyChanges,
        closePropertiesDialog: handleClosePropertiesDialog,
        controllerHandler: handleControllerHandler,
        propertyListener: handlePropertyListener,
      }}
    />
  );
}

export default CommonPropertiesWrapper;
