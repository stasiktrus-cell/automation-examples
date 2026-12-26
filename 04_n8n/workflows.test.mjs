import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

function loadWorkflow(name, lastNode) {
  const workflow = JSON.parse(readFileSync(new URL(`./${name}.json`, import.meta.url), 'utf8'));
  assert.equal(workflow.active, false);
  assert.equal(workflow.connections['Manual Trigger'].main[0][0].node, 'Demo data');
  assert.equal(workflow.connections['Demo data'].main[0][0].node, lastNode);
  const seed = workflow.nodes.find(node => node.name === 'Demo data');
  const process = workflow.nodes.find(node => node.name === lastNode);
  const fixtures = new Function(seed.parameters.jsCode)();
  return {
    fixtures,
    run: (items = fixtures) =>
      new Function('$input', process.parameters.jsCode)({
        all: () => items,
        first: () => items[0],
      }).map(item => item.json),
  };
}

test('routing normalizes inputs and reports review reasons', () => {
  const demo = loadWorkflow('lead-routing', 'Route leads');
  const results = demo.run();
  assert.deepEqual(results.map(row => row.queue), ['sales', 'support', 'manual_review', 'manual_review']);
  assert.equal(results[0].topic, 'order');
  assert.deepEqual(results[2].issues, ['unknown_topic']);
  assert.deepEqual(results[3].issues, ['invalid_email', 'empty_message']);
});

test('reconciliation handles split payments, duplicates, and balances', () => {
  const demo = loadWorkflow('invoice-reconciliation', 'Reconcile invoices');
  const [report] = demo.run();
  assert.equal(report.matchedPayments, 4);
  assert.equal(report.duplicatesIgnored, 1);
  assert.deepEqual(report.invoices.map(i => [i.status, i.balanceMinor]), [
    ['paid', 0], ['partial', 6000], ['overpaid', -1000], ['unpaid', 9000],
  ]);
  assert.deepEqual(report.review.map(row => row.reason), ['unknown_invoice']);
  assert.deepEqual(demo.run(), [report]);
});

test('conflicting transaction IDs and invalid amounts stay out of totals', () => {
  const demo = loadWorkflow('invoice-reconciliation', 'Reconcile invoices');
  const [{ json }] = demo.fixtures;
  const [report] = demo.run([{ json: { ...json, payments: [
    { id: 'SAME', invoiceId: 'INV-1', amountMinor: 5000 },
    { id: 'SAME', invoiceId: 'INV-1', amountMinor: 4000 },
    { id: 'BAD', invoiceId: 'INV-1', amountMinor: -5 },
  ] } }]);
  assert.equal(report.matchedPayments, 0);
  assert.equal(report.invoices[0].paidMinor, 0);
  assert.deepEqual(report.review.map(row => row.reason), [
    'conflicting_payment_id', 'conflicting_payment_id', 'invalid_amount',
  ]);
});
