import { render } from '@testing-library/react';
import { describe, it, expect } from 'vitest';
import { RunErrorIcon } from '@/components/ReadOnlyCanvas/RunSidePanel/JobRunLogs/RunErrorIcon';

describe('RunErrorIcon', () => {
  it('renders without crashing with default props', () => {
    const { container } = render(<RunErrorIcon />);
    const svg = container.querySelector('svg');
    expect(svg).toBeInTheDocument();
    expect(svg).toHaveAttribute('width', '18');
    expect(svg).toHaveAttribute('height', '18');
    expect(svg).toHaveAttribute('aria-hidden', 'true');
  });

  it('renders with custom size and className', () => {
    const { container } = render(<RunErrorIcon size={24} className="custom-icon" />);
    const svg = container.querySelector('svg');
    expect(svg).toHaveAttribute('width', '24');
    expect(svg).toHaveAttribute('height', '24');
    expect(svg).toHaveClass('custom-icon');
  });
});
