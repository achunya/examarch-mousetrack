/**
 * Google Form for the ExamArch pointer-input study: a short survey on cheating in
 * online exams that participants fill in with the mouse while the logger records.
 *
 * The study used a Russian translation of this form with the same items and order.
 *
 * script.google.com -> New project -> paste -> Run createForm -> allow access
 * -> the links appear in the Execution log.
 *
 * Everything is answered with the mouse: dropdown, single choice, checkboxes, grids.
 * No "Other" options and no text fields.
 */

const PARTICIPANTS = 100;   // participant codes p01..p100 in the dropdown

const T = {
  title: 'Survey: integrity of online exams (AITU research)',
  desc:
    'Diploma research at Astana IT University on online exam security and cheating ' +
    'detection. While you fill in this survey, the laptop records mouse movements, mouse ' +
    'button clicks and the timing of these events. The screen, keyboard, camera and ' +
    'microphone are not recorded. Answers and mouse data are stored under a participant ' +
    'code, without your name, and used only in anonymized form in the thesis and a ' +
    'research paper. There are no right or wrong answers. Participation is voluntary: you ' +
    'can stop at any time and your data will be deleted. Please use only the mouse.',
  done: 'Thank you! The survey is complete. Please call the researcher.',
  consentQ: 'Consent to participate',
  consentA: 'I have read the description above and agree to participate',
  codeQ: 'Participant code (from your card)',
  likert: ['Strongly disagree', 'Disagree', 'Neutral', 'Agree', 'Strongly agree'],
  accept: ['Completely unacceptable', 'Rather unacceptable', 'Neutral',
           'Rather acceptable', 'Completely acceptable'],
  fatigueQ: 'How tired are you right now?', fatigueLo: 'Not at all', fatigueHi: 'Very',
  lastPage: 'Almost done',
};

// Question table.
// type: mc (single choice), cb (checkboxes), grid (rows x likert|accept), page (page break)
const ITEMS = [
  { type: 'page', text: '1. About you' },
  { type: 'mc', text: ['Age', 'Under 18', '18–20', '21–23', '24 or older'] },
  { type: 'mc', text: ['Year of study', '1st year', '2nd year', '3rd year', '4th year', "Master's"] },
  { type: 'mc', text: ['Which hand do you usually use for the mouse?', 'Right', 'Left'] },
  { type: 'mc', text: ['How many hours a day do you use a mouse?', 'Less than 1', '1–3', '3–6', 'More than 6'] },
  { type: 'mc', text: ['Do you play computer games with a mouse?', 'No', 'Sometimes', 'Regularly'] },
  { type: 'mc', text: ['What do you usually use on a laptop?', 'Mouse', 'Touchpad', 'About equally'] },

  { type: 'page', text: '2. Online exam experience' },
  { type: 'mc', text: ['How many online exams or tests have you taken in the last year?',
                     'None', '1–3', '4–10', 'More than 10'] },
  { type: 'cb', text: ['Which monitoring tools have you seen in online exams? (select all that apply)',
                     'Browser extension proctoring (e.g. OES)', 'Safe Exam Browser',
                     'Camera in Teams / Zoom', 'Screen recording', 'No monitoring', "Don't know"] },
  { type: 'mc', text: ['Where do you prefer to take a multiple-choice test?',
                     'Online from home', 'Online in a university classroom', 'On paper', 'No preference'] },

  { type: 'page', text: '3. Cheating in online exams' },
  { type: 'grid', scale: 'likert',
    text: ['How much do you agree with these statements?',
         'Cheating is easier in an online exam than in an in-person exam',
         'Browser-based proctoring can be bypassed',
         'There are programs that answer a test automatically',
         'With remote access software (e.g. AnyDesk) another person can take the test for a student',
         'AI assistants have made cheating easier',
         'Cheating in online exams is common among people I know'] },
  { type: 'mc', text: ['Have you seen someone cheat in an online exam?',
                     'Yes, often', 'Yes, sometimes', 'No', 'Prefer not to say'] },
  { type: 'mc', text: ['In your opinion, what is the most common way of cheating in online exams?',
                     'Help from another person', 'Searching the internet during the test',
                     'AI assistants', 'Remote control of the computer', 'Automated scripts',
                     'Not sure'] },

  { type: 'page', text: '4. Attitude to protection measures' },
  { type: 'grid', scale: 'accept',
    text: ['How acceptable are these measures to you during an exam?',
         'Booting from a USB drive into a separate secure system instead of your own OS',
         'Analysis of mouse movements without recording the screen or keyboard',
         'Camera video',
         'Screen recording',
         'Blocking all programs except the exam'] },
  { type: 'grid', scale: 'likert',
    text: ['How much do you agree with these statements?',
         'A decision about cheating should be made by a person, not an algorithm',
         'Falsely accusing an honest student is worse than missing a cheater',
         'I would feel more at ease knowing everyone takes the exam in the same secure environment',
         'It is important to me to know what data are collected during an exam'] },
  { type: 'mc', text: ['What worries you most about proctoring?',
                     'Privacy', 'False accusations', 'Technical failures', 'Stress of being watched',
                     'Nothing worries me'] },
  { type: 'mc', text: ['Which measure would you choose if it were your decision?',
                     'A separate secure system booted from USB', 'Camera and proctoring',
                     'Behavior analysis (mouse) reviewed by a teacher', 'In-person exams only',
                     'No measures'] },
];

function buildForm() {
  const t = T;
  const form = FormApp.create(t.title);
  form.setCollectEmail(false)
      .setProgressBar(true)
      .setShowLinkToRespondAgain(false)
      .setAllowResponseEdits(false)
      .setPublishingSummary(false)
      .setConfirmationMessage(t.done)
      .setDescription(t.desc);

  // Start: consent + code
  form.addCheckboxItem().setTitle(t.consentQ).setChoiceValues([t.consentA]).setRequired(true);
  const codes = [];
  for (let i = 1; i <= PARTICIPANTS; i++) codes.push('p' + String(i).padStart(2, '0'));
  form.addListItem().setTitle(t.codeQ).setChoiceValues(codes).setRequired(true);

  ITEMS.forEach(it => {
    const v = it.text;
    if (it.type === 'page') {
      form.addPageBreakItem().setTitle(v);
    } else if (it.type === 'mc') {
      form.addMultipleChoiceItem().setTitle(v[0]).setChoiceValues(v.slice(1)).setRequired(true);
    } else if (it.type === 'cb') {
      form.addCheckboxItem().setTitle(v[0]).setChoiceValues(v.slice(1)).setRequired(true);
    } else if (it.type === 'grid') {
      form.addGridItem().setTitle(v[0]).setRows(v.slice(1))
          .setColumns(t[it.scale]).setRequired(true);
    }
  });

  form.addPageBreakItem().setTitle(t.lastPage);
  form.addScaleItem().setTitle(t.fatigueQ)
      .setBounds(1, 5).setLabels(t.fatigueLo, t.fatigueHi).setRequired(true);

  try { form.setPublished(true); } catch (e) { /* older API: publish in the editor */ }
  form.setAcceptingResponses(true);
  return form;
}

function createForm() {
  const f = buildForm();
  Logger.log('respondents: ' + f.getPublishedUrl());
  Logger.log('editor:      ' + f.getEditUrl());
}
