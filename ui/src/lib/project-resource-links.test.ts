import assert from 'node:assert/strict';
import test from 'node:test';

import { toggleResourceId, unavailableResourceIds } from './project-resource-links.ts';

test('toggling adds once and removes only the requested resource', () => {
  assert.deepEqual(toggleResourceId(['h1'], 'h2', true), ['h1', 'h2']);
  assert.deepEqual(toggleResourceId(['h1', 'h1'], 'h1', true), ['h1']);
  assert.deepEqual(toggleResourceId(['h1', 'h2'], 'h1', false), ['h2']);
});

test('unavailable references stay identifiable instead of being silently dropped', () => {
  assert.deepEqual(unavailableResourceIds(['h1', 'private-env', 'private-env'], ['h1']), ['private-env']);
});
