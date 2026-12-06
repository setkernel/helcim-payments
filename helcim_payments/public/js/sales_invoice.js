// Copyright (c) 2026, SetKernel Digital Inc. and contributors
// License: MIT. See LICENSE
frappe.ui.form.on("Sales Invoice", {
  refresh(frm) {
    const doc = frm.doc;
    if (
      !(
        doc.docstatus === 1 &&
        doc.is_return &&
        doc.return_against &&
        doc.outstanding_amount < 0
      )
    )
      return;
    if (!frappe.user.has_role(["Accounts Manager", "System Manager"])) return;
    frm.add_custom_button(
      __("Refund to card via Helcim"),
      async () => {
        const { message: plan } = await frappe.call({
          method: "helcim_payments.refund.preview_refund",
          args: { credit_note: doc.name },
          freeze: true,
        });
        const what =
          plan.kind === "reverse"
            ? __("Helcim will cancel the payment before it settles (no fee).")
            : __("Helcim will refund it from settled funds.");
        frappe.confirm(
          __(
            "Send {0} back to card {1} (Helcim transaction {2})? {3} This cannot be undone.",
            [
              format_currency(plan.amount, plan.currency),
              plan.card || "",
              plan.transaction_id,
              what,
            ]
          ),
          async () => {
            const { message: done } = await frappe.call({
              method: "helcim_payments.refund.refund_credit_note",
              args: { credit_note: doc.name },
              freeze: true,
            });
            if (done.payment_entry) {
              frappe.show_alert({
                message: __("Refunded. Payment Entry {0} recorded.", [
                  done.payment_entry,
                ]),
                indicator: "green",
              });
            } else {
              frappe.msgprint({
                title: __("Refunded in Helcim"),
                message: done.message,
                indicator: "orange",
              });
            }
            frm.reload_doc();
          }
        );
      },
      __("Create")
    );
  },
});
