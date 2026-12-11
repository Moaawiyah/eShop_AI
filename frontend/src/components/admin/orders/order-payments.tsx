import { TableHead, TableRegion } from "@/components/admin/data-table";
import { SimulatedPaymentNotice } from "@/components/payment/simulated-payment-notice";
import type { AdminOrderDetail } from "@/lib/api/models";
import { formatDateTime } from "@/lib/commerce/order-status";
import { formatUsd } from "@/lib/format/money";

const OUTCOME: Record<AdminOrderDetail["payments"][number]["outcome"], string> =
  {
    approved: "Approved",
    declined: "Declined",
    processing_error: "Processing error",
  };

/** Simulated payment attempts (never real card data). */
export function OrderPayments({
  payments,
}: {
  payments: AdminOrderDetail["payments"];
}) {
  return (
    <section aria-labelledby="payments-heading" className="space-y-3">
      <h2 id="payments-heading" className="text-lg font-semibold">
        Payments
      </h2>
      <SimulatedPaymentNotice />
      {payments.length === 0 ? (
        <p className="text-sm text-muted-foreground">No payment attempts.</p>
      ) : (
        <TableRegion label="Payment attempts">
          <TableHead
            columns={["Time", "Outcome", "Amount", "Simulator reference"]}
          />
          <tbody className="divide-y">
            {payments.map((payment) => (
              <tr key={payment.reference}>
                <td className="px-4 py-3 whitespace-nowrap">
                  <time dateTime={payment.created_at}>
                    {formatDateTime(payment.created_at)}
                  </time>
                </td>
                <td className="px-4 py-3">{OUTCOME[payment.outcome]}</td>
                <td className="px-4 py-3 tabular-nums">
                  {formatUsd(payment.amount_cents)}
                </td>
                <td className="px-4 py-3 font-mono break-all">
                  {payment.reference}
                </td>
              </tr>
            ))}
          </tbody>
        </TableRegion>
      )}
    </section>
  );
}
