import { describe, it, expect, vi, beforeAll } from 'vitest';
import { screen, fireEvent } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState, type JSX } from 'react';
import { renderWithProviders } from '../../../../../utils/renderWithProviders';
import { KeywordCountPanelBody } from '@/components/PropertiesPanel/CustomPanels/KeywordCount';
import type { ElyraController, OperatorFeature } from '@/types';

interface MockControllerHarness {
  controller: ElyraController;
  store: Record<string, unknown>;
  updatePropertyValue: ReturnType<typeof vi.fn>;
}

/** Seeds the Redux `operators` slice with keyword_count attribute metadata. */
function createOperatorsState(attributes: Record<string, OperatorFeature>) {
  return {
    operators: {
      metadata: {
        keyword_count: {
          label: 'Keyword Count',
          category: 'Functional',
          description: null,
          features: {},
          required_features: [],
          attributes,
        },
      },
      featureOptions: {},
      nodeFeatures: {},
      loading: false,
      featuresLoading: false,
      error: null,
    },
  };
}

function makeController(
  initialValues: Record<string, unknown> = {},
  appDataOverrides: Record<string, unknown> = {}
): MockControllerHarness {
  const store: Record<string, unknown> = { ...initialValues };
  const updatePropertyValue = vi.fn((ref: { name: string }, value: unknown) => {
    store[ref.name] = value;
  });
  const controller: ElyraController = {
    getAppData: vi.fn(() => ({ ...appDataOverrides })),
    getPropertyValue: vi.fn((ref: { name: string }) => store[ref.name]),
    updatePropertyValue,
    setSaveButtonDisable: vi.fn(),
    getPropertyValues: vi.fn(() => ({ ...store })),
  };
  return { controller, store, updatePropertyValue };
}

/** Stateful wrapper so Carbon controlled updates re-render KeywordCountPanelBody. */
function StatefulPanel({
  initialValues = {},
  appData = {},
  onUpdate,
}: {
  initialValues?: Record<string, unknown>;
  appData?: Record<string, unknown>;
  onUpdate?: (name: string, value: unknown) => void;
}): JSX.Element {
  const [values, setValues] = useState<Record<string, unknown>>(initialValues);
  const controller: ElyraController = {
    getAppData: () => ({ ...appData }),
    getPropertyValue: ({ name }) => values[name],
    updatePropertyValue: ({ name }, value) => {
      onUpdate?.(name, value);
      setValues((prev) => ({ ...prev, [name]: value }));
    },
    setSaveButtonDisable: vi.fn(),
    getPropertyValues: () => values,
  };
  return <KeywordCountPanelBody controller={controller} />;
}

describe('KeywordCountPanelBody', () => {
  beforeAll(() => {
    if (!Element.prototype.scrollIntoView) {
      Element.prototype.scrollIntoView = vi.fn();
    }
  });

  it('renders literal mode defaults with case_sensitive and whole_word toggles', () => {
    const { controller } = makeController();
    renderWithProviders(<KeywordCountPanelBody controller={controller} />);

    expect(document.getElementById('keyword-count-keywords')).not.toBeNull();
    expect(document.getElementById('keyword-count-match-mode')).not.toBeNull();
    expect(document.getElementById('keyword-count-case-sensitive')).not.toBeNull();
    expect(document.getElementById('keyword-count-whole-word')).not.toBeNull();
    expect(document.getElementById('keyword-count-language')).toBeNull();
    expect(document.getElementById('keyword-count-lemmatizer-model')).toBeNull();
  });

  it('populates existing saved keywords and mode values on open', () => {
    const { controller } = makeController({
      keywords: ['contract', 'liability'],
      match_mode: 'stem',
      language: 'german',
    });
    renderWithProviders(<KeywordCountPanelBody controller={controller} />);

    expect(screen.getByText('contract')).toBeDefined();
    expect(screen.getByText('liability')).toBeDefined();
    expect(document.getElementById('keyword-count-language')).not.toBeNull();
    expect(document.getElementById('keyword-count-case-sensitive')).toBeNull();
    expect(document.getElementById('keyword-count-whole-word')).toBeNull();
  });

  it('commits keywords preserving commas and rejects whitespace padding and >50 code points', async () => {
    const updates: Array<[string, unknown]> = [];
    renderWithProviders(
      <StatefulPanel onUpdate={(name, val) => { updates.push([name, val]); }} />
    );

    const input = document.getElementById('keyword-count-keywords') as HTMLInputElement;

    // Leading whitespace rejected
    await userEvent.type(input, ' padded{Enter}');
    expect(
      screen.getByText('Remove leading or trailing whitespace before adding this keyword.')
    ).toBeDefined();
    expect(updates).toHaveLength(0);

    // >50 code points rejected
    await userEvent.clear(input);
    await userEvent.type(input, `${'a'.repeat(51)}{Enter}`);
    expect(
      screen.getByText('Each keyword must be at most 50 Unicode code points.')
    ).toBeDefined();
    expect(updates).toHaveLength(0);

    // Phrase with comma preserved intact
    await userEvent.clear(input);
    await userEvent.type(input, 'Smith, Jr.{Enter}');
    expect(screen.getByText('Smith, Jr.')).toBeDefined();
    expect(updates[updates.length - 1]).toEqual(['keywords', ['Smith, Jr.']]);

    // Case-insensitive literal collision rejected
    await userEvent.type(input, 'smith, jr.{Enter}');
    expect(
      screen.getByText(
        '"smith, jr." matches existing keyword "Smith, Jr." under current literal normalization settings.'
      )
    ).toBeDefined();
  });

  it('disables entry at 20 keywords while keeping row Remove buttons enabled', async () => {
    const twentyKeywords = Array.from({ length: 20 }, (_, i) => `term_${i}`);
    renderWithProviders(<StatefulPanel initialValues={{ keywords: twentyKeywords }} />);

    const input = document.getElementById('keyword-count-keywords') as HTMLInputElement;
    expect(input.disabled).toBe(true);
    expect(screen.getByRole('button', { name: /add/i })).toHaveProperty('disabled', true);
    expect(
      screen.getByText('Maximum of 20 keywords reached. Remove a keyword to add another.')
    ).toBeDefined();

    // Remove first item -> input re-enables
    const removeButtons = screen.getAllByRole('button', { name: 'Remove' });
    expect(removeButtons[0]).toHaveProperty('disabled', false);
    await userEvent.click(removeButtons[0] as HTMLElement);
    expect((document.getElementById('keyword-count-keywords') as HTMLInputElement).disabled).toBe(
      false
    );
  });

  it('resets literal booleans when switching literal -> stem and clears lemmatizer_model when leaving lemma', async () => {
    const updates: Array<[string, unknown]> = [];
    renderWithProviders(
      <StatefulPanel
        initialValues={{
          keywords: ['run'],
          match_mode: 'literal',
          case_sensitive: true,
          whole_word: false,
        }}
        onUpdate={(name, val) => { updates.push([name, val]); }}
      />
    );

    // Switch literal -> stem
    const modeDropdown = screen.getByRole('combobox', { name: /match mode/i });
    await userEvent.click(modeDropdown);
    await userEvent.click(screen.getByRole('option', { name: /stem/i }));

    expect(updates).toContainEqual(['match_mode', 'stem']);
    expect(updates).toContainEqual(['case_sensitive', false]);
    expect(updates).toContainEqual(['whole_word', true]);
    expect(updates).toContainEqual(['lemmatizer_model', undefined]);
    expect(updates).toContainEqual(['language', 'english']);
    expect(document.getElementById('keyword-count-language')).not.toBeNull();
    expect(document.getElementById('keyword-count-case-sensitive')).toBeNull();

    // Switch stem -> lemma
    await userEvent.click(screen.getByRole('combobox', { name: /match mode/i }));
    await userEvent.click(screen.getByRole('option', { name: /lemma/i }));

    expect(document.getElementById('keyword-count-lemmatizer-model')).not.toBeNull();
    expect(screen.getByText('Pre-installed spaCy model required')).toBeDefined();

    // Invalid path-like model shows identifier error
    const modelInput = document.getElementById('keyword-count-lemmatizer-model') as HTMLInputElement;
    fireEvent.change(modelInput, { target: { value: './models/en' } });
    expect(
      screen.getByText(
        'Model name must be a plain Python identifier (letters, digits, and underscores only; no paths or URLs).'
      )
    ).toBeDefined();

    // Valid package name clears error
    fireEvent.change(modelInput, { target: { value: 'en_core_web_sm' } });
    expect(modelInput.getAttribute('aria-invalid')).not.toBe('true');

    // Switch lemma -> literal clears lemmatizer_model to undefined (not '')
    updates.length = 0;
    await userEvent.click(screen.getByRole('combobox', { name: /match mode/i }));
    await userEvent.click(screen.getByRole('option', { name: /literal/i }));

    expect(updates).toContainEqual(['match_mode', 'literal']);
    expect(updates).toContainEqual(['lemmatizer_model', undefined]);
    expect(document.getElementById('keyword-count-lemmatizer-model')).toBeNull();
    expect(document.getElementById('keyword-count-case-sensitive')).not.toBeNull();
  });

  it('shows inline error on blank doc_column inside Advanced configuration accordion', async () => {
    renderWithProviders(<StatefulPanel initialValues={{ keywords: ['contract'] }} />);

    await userEvent.click(screen.getByRole('button', { name: /advanced configuration/i }));
    const docColInput = document.getElementById('keyword-count-doc-column') as HTMLInputElement;
    expect(docColInput.value).toBe('content');

    fireEvent.change(docColInput, { target: { value: '   ' } });
    expect(screen.getByText('Document content column cannot be blank.')).toBeDefined();
  });

  it('surfaces inline errors for pre-existing invalid config without mutating on open', () => {
    const { controller, updatePropertyValue } = makeController({
      keywords: ['Contract', 'contract'],
      match_mode: 'literal',
      case_sensitive: false,
    });
    renderWithProviders(<KeywordCountPanelBody controller={controller} />);

    expect(screen.getByText('Invalid keyword list')).toBeDefined();
    expect(updatePropertyValue).not.toHaveBeenCalled();
  });

  it('renders read-only values without editable inputs in read-only mode', () => {
    const { controller } = makeController(
      { keywords: ['contract'], match_mode: 'literal' },
      { readOnly: true }
    );
    renderWithProviders(<KeywordCountPanelBody controller={controller} />);

    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Remove' })).toBeNull();
    expect(screen.queryByRole('combobox', { name: /match mode/i })).toBeNull();
    expect(screen.getByText('contract')).toBeDefined();
    expect(document.getElementById('keyword-count-match-mode')?.textContent).toBe('Literal');
  });

  it('renders malformed non-string keyword entries safely and displays invalid_entry banner', () => {
    const { controller, updatePropertyValue } = makeController({
      keywords: [{ bad: 1 }, 'valid'],
      match_mode: 'literal',
    });
    renderWithProviders(<KeywordCountPanelBody controller={controller} />);

    expect(screen.getByText('{"bad":1}')).toBeDefined();
    expect(screen.getByText('Invalid keyword list')).toBeDefined();
    expect(screen.getByText('Keyword #1 is empty or invalid. Remove it to continue.')).toBeDefined();
    expect(updatePropertyValue).not.toHaveBeenCalled();
  });

  it('prefers operator metadata defaults from the Redux store over static fallback defaults', async () => {
    const { controller } = makeController();
    renderWithProviders(<KeywordCountPanelBody controller={controller} />, {
      preloadedState: createOperatorsState({
        match_mode: { type: 'string', default: 'stem' },
        language: { type: 'string', default: 'french' },
        doc_column: { type: 'string', default: 'body' },
      }),
    });

    expect(document.getElementById('keyword-count-language')).not.toBeNull();
    expect(screen.getByRole('combobox', { name: /stem language/i }).textContent).toContain('French');

    await userEvent.click(screen.getByRole('button', { name: /advanced configuration/i }));
    expect((document.getElementById('keyword-count-doc-column') as HTMLInputElement).value).toBe(
      'body'
    );
  });
});
