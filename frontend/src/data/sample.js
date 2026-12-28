import { addDays, getLocalDateStr, makeDoseSlotKey } from '../lib/utils'

// ==============================================================================
// ISOLATED DEMO SAMPLE DATA ONLY
// Never used in live Supabase / FastAPI mode. Not medical advice.
// Dates are computed relative to today so the demo always feels realistic.
// ==============================================================================

export function buildSampleProfile() {
  return {
    id: 'demo-user-001',
    fullName: 'Asha Rao',
    email: 'asha.rao@demo.meditrack.local',
    phone: '+91 98765 43210',
    dateOfBirth: '1991-05-14',
    avatarUrl: '',
    emailVerified: false, // Honest: demo profile is not verified via Supabase
  }
}

export function buildInitialDemoState() {
  const today = getLocalDateStr()

  const prescriptions = [
    {
      id: 'rx_sample_1',
      fileName: 'city_care_clinic_rx.pdf',
      fileType: 'application/pdf',
      fileSize: 248320,
      uploadedAt: `${addDays(today, -22)}T10:15:00`,
      prescriptionDate: addDays(today, -22),
      clinicName: 'City Care Specialty Clinic',
      doctorName: 'Dr. Kavita Nair',
      notes: 'Follow up after 3 months with blood panel.',
      status: 'Verified',
      isDemoSample: true,
      medicineIds: ['med_metformin', 'med_amlodipine'],
    },
    {
      id: 'rx_sample_2',
      fileName: 'wellness_followup_rx.png',
      fileType: 'image/png',
      fileSize: 614400,
      uploadedAt: `${addDays(today, -12)}T16:40:00`,
      prescriptionDate: addDays(today, -12),
      clinicName: 'Sunrise Health Center',
      doctorName: 'Dr. Rohan Mehta',
      notes: 'Continue vitamin D3 supplement for 30 days.',
      status: 'Verified',
      isDemoSample: true,
      medicineIds: ['med_vitd3'],
    },
  ]

  const medicines = [
    {
      id: 'med_metformin',
      name: 'Metformin',
      genericName: 'Metformin Hydrochloride',
      dosage: '500 mg',
      form: 'Tablet',
      frequency: 'Twice daily',
      times: ['08:00', '20:00'],
      start: addDays(today, -22),
      end: addDays(today, 68),
      instructions: 'After breakfast and after dinner',
      notes: 'Swallow whole with water.',
      status: 'Active',
      verified: true,
      source: 'prescription',
      prescriptionId: 'rx_sample_1',
      doctorName: 'Dr. Kavita Nair',
    },
    {
      id: 'med_amlodipine',
      name: 'Amlodipine',
      genericName: 'Amlodipine Besylate',
      dosage: '5 mg',
      form: 'Tablet',
      frequency: 'Once daily (Morning)',
      times: ['09:00'],
      start: addDays(today, -22),
      end: addDays(today, 68),
      instructions: 'Take at the same time each morning',
      notes: 'Monitor blood pressure weekly.',
      status: 'Active',
      verified: true,
      source: 'prescription',
      prescriptionId: 'rx_sample_1',
      doctorName: 'Dr. Kavita Nair',
    },
    {
      id: 'med_vitd3',
      name: 'Vitamin D3',
      genericName: 'Cholecalciferol',
      dosage: '1000 IU',
      form: 'Capsule',
      frequency: 'Once daily',
      times: ['13:00'],
      start: addDays(today, -12),
      end: addDays(today, 18),
      instructions: 'With lunch for better absorption',
      notes: '',
      status: 'Active',
      verified: true,
      source: 'prescription',
      prescriptionId: 'rx_sample_2',
      doctorName: 'Dr. Rohan Mehta',
    },
    {
      id: 'med_cetirizine',
      name: 'Cetirizine',
      genericName: 'Cetirizine Hydrochloride',
      dosage: '10 mg',
      form: 'Tablet',
      frequency: 'Once daily (Night)',
      times: ['21:30'],
      start: addDays(today, -3),
      end: addDays(today, 4),
      instructions: 'After dinner; may cause mild drowsiness',
      notes: 'Short seasonal course (sample manually added).',
      status: 'Active',
      verified: false,
      source: 'manual',
      prescriptionId: null,
      doctorName: '',
    },
    {
      id: 'med_amoxicillin',
      name: 'Amoxicillin',
      genericName: 'Amoxicillin Trihydrate',
      dosage: '250 mg',
      form: 'Capsule',
      frequency: 'Three times daily',
      times: ['08:00', '14:00', '20:00'],
      start: addDays(today, -35),
      end: addDays(today, -28),
      instructions: 'Finish the full prescribed course',
      notes: 'Completed 7-day sample course.',
      status: 'Completed',
      verified: true,
      source: 'manual',
      prescriptionId: null,
      doctorName: 'Dr. Kavita Nair',
    },
  ]

  // Seed realistic dose history for the previous 13 days + morning today.
  // Never auto-marks upcoming doses as Taken.
  const doseLogs = {}
  const seedPattern = {
    '-1': { met08: 'Taken', aml09: 'Taken', vit13: 'Taken', cet21: 'Taken', met20: 'Taken' },
    '-2': { met08: 'Taken', aml09: 'Missed', vit13: 'Taken', cet21: 'Skipped', met20: 'Taken' },
    '-3': { met08: 'Taken', aml09: 'Taken', vit13: 'Taken', cet21: 'Taken', met20: 'Taken' },
    '-4': { met08: 'Taken', aml09: 'Taken', vit13: 'Skipped', met20: 'Taken' },
    '-5': { met08: 'Taken', aml09: 'Taken', vit13: 'Taken', met20: 'Taken' },
    '-6': { met08: 'Missed', aml09: 'Taken', vit13: 'Taken', met20: 'Taken' },
    '-7': { met08: 'Taken', aml09: 'Taken', vit13: 'Taken', met20: 'Taken' },
    '-8': { met08: 'Taken', aml09: 'Taken', vit13: 'Taken', met20: 'Missed' },
    '-9': { met08: 'Taken', aml09: 'Missed', vit13: 'Taken', met20: 'Taken' },
    '-10': { met08: 'Taken', aml09: 'Taken', vit13: 'Taken', met20: 'Taken' },
    '-11': { met08: 'Taken', aml09: 'Taken', vit13: 'Taken', met20: 'Taken' },
    '-12': { met08: 'Taken', aml09: 'Taken', vit13: 'Skipped', met20: 'Taken' },
    '-13': { met08: 'Taken', aml09: 'Taken', met20: 'Taken' },
  }

  Object.entries(seedPattern).forEach(([offsetStr, entries]) => {
    const dateStr = addDays(today, Number(offsetStr))
    const map = [
      ['met08', 'med_metformin', '08:00'],
      ['met20', 'med_metformin', '20:00'],
      ['aml09', 'med_amlodipine', '09:00'],
      ['vit13', 'med_vitd3', '13:00'],
      ['cet21', 'med_cetirizine', '21:30'],
    ]
    map.forEach(([key, medId, time]) => {
      const status = entries[key]
      if (!status) return
      doseLogs[makeDoseSlotKey(dateStr, medId, time)] = {
        status,
        actionAt: status === 'Missed' ? null : `${dateStr}T${time}:00`,
      }
    })
  })

  // Seed one explicitly confirmed morning dose today so the dashboard shows active progress
  doseLogs[makeDoseSlotKey(today, 'med_metformin', '08:00')] = {
    status: 'Taken',
    actionAt: `${today}T08:04:00`,
  }

  const activity = [
    {
      id: 'act_1',
      type: 'dose',
      text: 'Metformin 500 mg (08:00) marked as Taken (sample)',
      timestamp: `${today}T08:04:00`,
    },
    {
      id: 'act_2',
      type: 'medicine',
      text: 'Added Cetirizine 10 mg manually (unverified sample)',
      timestamp: `${addDays(today, -3)}T19:12:00`,
    },
    {
      id: 'act_3',
      type: 'prescription',
      text: 'Verified wellness_followup_rx.png — 1 medicine saved (sample)',
      timestamp: `${addDays(today, -12)}T16:45:00`,
    },
    {
      id: 'act_4',
      type: 'prescription',
      text: 'Verified city_care_clinic_rx.pdf — 2 medicines saved (sample)',
      timestamp: `${addDays(today, -22)}T10:22:00`,
    },
  ]

  const chatMessages = [
    {
      id: 'msg_welcome',
      role: 'assistant',
      text:
        'Hello! I am the MediTrack AI Assistant (Demo Preview).\n\nI can answer questions using your sample saved medicines and schedule—for example, what you have coming up today or what an instruction means.\n\nNote: Live Groq + Hugging Face + FAISS RAG retrieval is not connected yet. For medical decisions, always consult your doctor or pharmacist.',
      timestamp: new Date().toISOString(),
      sources: [],
    },
  ]

  return {
    prescriptions,
    medicines,
    doseLogs,
    activity,
    chatMessages,
  }
}

// Sample OCR extraction returned ONLY in Demo Mode when testing the Upload workflow.
// Always flagged clearly as unverified demo output — never claims the file was actually read.
export function buildSampleExtraction(fileName = 'uploaded_prescription') {
  const today = getLocalDateStr()
  return {
    clinicName: 'Metro Health Clinic (Sample)',
    doctorName: 'Dr. Priya Sharma (Sample)',
    prescriptionDate: today,
    notes: 'Demo placeholder — replace with real OCR output once FastAPI is connected.',
    sourceFileName: fileName,
    medicines: [
      {
        id: 'draft_1',
        name: 'Pantoprazole',
        genericName: 'Pantoprazole Sodium',
        dosage: '40 mg',
        form: 'Tablet',
        frequency: 'Once daily (Morning)',
        times: ['07:30'],
        start: today,
        end: addDays(today, 13),
        instructions: 'Take 30 minutes before breakfast',
        confidence: 'high',
        warnings: {},
      },
      {
        id: 'draft_2',
        name: 'Azithromycin',
        genericName: '',
        dosage: '500 mg?',
        form: 'Tablet',
        frequency: 'Once daily',
        times: ['13:00'],
        start: today,
        end: '',
        instructions: 'Verify duration with original prescription',
        confidence: 'low',
        warnings: {
          dosage: 'Unclear handwriting — verify exact strength (250 mg vs 500 mg).',
          end: 'End date could not be read — please enter the prescribed end date.',
        },
      },
    ],
  }
}
