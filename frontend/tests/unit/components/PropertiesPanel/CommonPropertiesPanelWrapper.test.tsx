import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render } from '@testing-library/react';
import { Provider } from 'react-redux';
import { configureStore } from '@reduxjs/toolkit';
import { IntlProvider } from 'react-intl';
import CommonPropertiesPanelWrapper from '@/components/PropertiesPanel/CommonPropertiesPanelWrapper';
import { store } from '@/store';
import { setOperatorMetadata } from '@/slices/operatorsSlice';
import { ingestOperatorFixture } from '../../../mocks/fixtures/operator.fixture';
import type { ElyraController, OperatorMetadata } from '@/types';

describe('CommonPropertiesPanelWrapper', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    store.dispatch(setOperatorMetadata({}));
  });

  it('static id() returns the expected panel id', () => {
    expect(CommonPropertiesPanelWrapper.id()).toBe('common_properties_panel');
  });

  it('renderPanel() returns a React element', () => {
    const controller = {
      getAppData: vi.fn(() => ({})),
      getPropertyValue: vi.fn(),
      getPropertyValues: vi.fn(() => ({})),
      updatePropertyValue: vi.fn(),
      setSaveButtonDisable: vi.fn(),
    };
    const wrapper = new CommonPropertiesPanelWrapper({}, controller, {});
    const element = wrapper.renderPanel();
    expect(element).toBeDefined();
    expect(element.type).toBeDefined();
  });

  it('constructor stores parameters, controller, data', () => {
    const params = { a: 1 };
    const controller: ElyraController = {
      getAppData: vi.fn(() => ({})),
      getPropertyValue: vi.fn(),
      getPropertyValues: vi.fn(() => ({})),
      updatePropertyValue: vi.fn(),
      setSaveButtonDisable: vi.fn(),
    };
    const data = { b: 2 };
    const wrapper = new CommonPropertiesPanelWrapper(params, controller, data);
    expect(wrapper).toBeDefined();
  });

  describe('Redux context boundary (Elyra CommonProperties shadowing)', () => {
    const ingestMetadata: Record<string, OperatorMetadata> = {
      ingest_source: ingestOperatorFixture,
    };

    it('restores application Redux access to read operator metadata when rendered inside Elyra CommonProperties Provider', () => {
      // Seed operator metadata into the application Redux store using the standard ingest_source fixture
      store.dispatch(setOperatorMetadata(ingestMetadata));

      // Elyra's CommonProperties renders custom panels inside its own Redux Provider
      // with Elyra-specific state, shadowing the outer application Redux context.
      const elyraPropertiesStore = configureStore({
        reducer: (state = { elyraPropertiesInternal: true }) => state,
      });

      const controller: ElyraController = {
        getAppData: vi.fn(() => ({
          nodeId: 'node-test',
          pipelineFlow: {
            pipelines: [{ nodes: [{ id: 'node-test', op: 'ingest_source' }] }],
          },
          nodeFeatureMap: {},
          featuresLoading: false,
        })),
        getPropertyValue: vi.fn(() => undefined),
        getPropertyValues: vi.fn(() => ({})), // provider missing -> disabled
        updatePropertyValue: vi.fn(),
        setSaveButtonDisable: vi.fn(),
      };

      const wrapper = new CommonPropertiesPanelWrapper({}, controller, {});

      render(
        <Provider store={elyraPropertiesStore}>
          <IntlProvider locale="en" defaultLocale="en">
            {wrapper.renderPanel()}
          </IntlProvider>
        </Provider>
      );

      // CommonPropertiesPanel should successfully retrieve operator metadata from the application store
      // via the Provider in CommonPropertiesPanelWrapper.renderPanel(), identifying the missing required parameter
      expect(controller.setSaveButtonDisable).toHaveBeenLastCalledWith(true);
    });

    it('enables Save when required parameters are satisfied in the application Redux store under Elyra context', () => {
      store.dispatch(setOperatorMetadata(ingestMetadata));

      const elyraPropertiesStore = configureStore({
        reducer: (state = { elyraPropertiesInternal: true }) => state,
      });

      const controller: ElyraController = {
        getAppData: vi.fn(() => ({
          nodeId: 'node-test',
          pipelineFlow: {
            pipelines: [{ nodes: [{ id: 'node-test', op: 'ingest_source' }] }],
          },
          nodeFeatureMap: {},
          featuresLoading: false,
        })),
        getPropertyValue: vi.fn(() => undefined),
        getPropertyValues: vi.fn(() => ({ provider: 'filesystem' })),
        updatePropertyValue: vi.fn(),
        setSaveButtonDisable: vi.fn(),
      };

      const wrapper = new CommonPropertiesPanelWrapper({}, controller, {});

      render(
        <Provider store={elyraPropertiesStore}>
          <IntlProvider locale="en" defaultLocale="en">
            {wrapper.renderPanel()}
          </IntlProvider>
        </Provider>
      );

      expect(controller.setSaveButtonDisable).toHaveBeenLastCalledWith(false);
    });
  });
});
