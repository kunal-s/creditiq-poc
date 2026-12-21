// A loan against property case with a rich record (a PAN, other income, two owners and a person who
// owns but is not an applicant), for the Overview's applicants and properties block and the changes
// made from it. Every name here is fictional.
import type { LapCaseDetail } from "../../src/api/types";
import type { MockApi } from "../support/api";
import { LAP_CASE, withLapCase } from "./lapChecklist";

export { LAP_CASE };

export const LAP_OVERVIEW_RECORD: LapCaseDetail = {
  case_id: LAP_CASE,
  loan: { case_type: "bt_top_up", loan_amount_inr: 8_500_000 },
  applicants: [
    {
      key: "a1",
      seq: 1,
      name: "Nisha Kale",
      role: "applicant",
      profile: "senp",
      values: {
        name: "Nisha Kale",
        role: "applicant",
        profile: "senp",
        pan: "ABCDE1234F",
        other_income: ["rental"],
      },
      role_label: "Applicant",
      profile_label: "Self-employed non-professional",
    },
    {
      key: "a2",
      seq: 2,
      name: "Vikram Kale",
      role: "co_applicant",
      profile: "salaried",
      values: {
        name: "Vikram Kale",
        role: "co_applicant",
        profile: "salaried",
        pan: "PQRST6789K",
        relationship: "spouse",
      },
      role_label: "Co-applicant",
      profile_label: "Salaried",
    },
  ],
  properties: [
    {
      key: "p1",
      seq: 1,
      values: {
        city: "Pune",
        pin: "411038",
        property_type: "residential_flat",
        occupancy: "self_occupied_residence",
        declared_value_inr: 15_000_000,
        owners: ["a1", "a2"],
        other_owners: ["Ramesh Kale"],
      },
    },
  ],
};

/** The LAP case of lapChecklist, with the richer record. */
export function withLapOverview(api: MockApi): MockApi {
  withLapCase(api);
  api.lapCases.set(LAP_CASE, structuredClone(LAP_OVERVIEW_RECORD));
  return api;
}
