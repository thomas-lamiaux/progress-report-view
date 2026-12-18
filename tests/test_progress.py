import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from progress_viewer.progress import GoalSnapshot, History, Rollout, format_model_label, parse_report
from progress_viewer.demo import example


def report(milestone=0, assessment='Normal', title='Test', notes='Working', check=None,
           percent=None, status='In progress'):
    evidence = 'Confirmed result' if milestone else '—'
    token = f'Check-in: {check}\n' if check else ''
    estimate = f'{percent}% | ' if percent is not None else ''
    return (f'**Task progress**\n{token}'
            f'- [ ] T1 | {title} | {status} | {estimate}{milestone} | {assessment} | '
            f'Agent (On it) | {evidence} | {notes}')


def event(timestamp, payload, kind='event_msg'):
    stamp = datetime.fromtimestamp(timestamp, timezone.utc).isoformat()
    return {'timestamp': stamp, 'type': kind, 'payload': payload}


def message(timestamp, text, role='assistant'):
    return event(timestamp, {'type': 'message', 'role': role, 'phase': 'commentary',
                             'content': [{'text': text}]}, 'response_item')


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.history = History()
        self.history.record(event(100, {'type': 'task_started', 'turn_id': 'turn'}))
        self.history.record(message(110, report()))

    def test_format_model_label(self):
        self.assertEqual(format_model_label('gpt-6.2-sol', 'medium'), 'Sol 6.2 Medium')
        self.assertEqual(format_model_label('gpt-6-astra', 'high'), 'Astra High')
        self.assertEqual(format_model_label('custom-model', None), 'custom-model')
        self.assertIsNone(format_model_label(None, 'high'))

    def test_model_label_follows_current_turn_and_survives_stop(self):
        self.history.record(event(120, {'turn_id': 'turn', 'model': 'gpt-6.2-sol',
                                        'effort': 'medium'}, 'turn_context'))
        self.assertEqual(self.history.model_label, 'Sol 6.2 Medium')
        self.history.record(event(130, {'type': 'turn_aborted', 'turn_id': 'turn'}))
        self.assertEqual(self.history.model_label, 'Sol 6.2 Medium')
        self.history.record(event(140, {'type': 'task_started', 'turn_id': 'next'}))
        self.history.record(event(150, {'turn_id': 'turn', 'model': 'outdated'}, 'turn_context'))
        self.assertIsNone(self.history.model_label)
        self.history.record(event(160, {'turn_id': 'next', 'model': 'gpt-6-astra',
                                        'effort': 'high'}, 'turn_context'))
        self.assertEqual(self.history.model_label, 'Astra High')

    def test_rollout_refreshes_model_selection_without_a_new_report(self):
        def context(timestamp, turn_id, model, effort):
            return event(timestamp, {'turn_id': turn_id, 'model': model, 'effort': effort},
                         'turn_context')

        def selection(timestamp, model, effort):
            return event(timestamp, {'type': 'thread_settings_applied',
                                     'thread_settings': {'model': model,
                                                         'reasoning_effort': effort}})

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'session.jsonl'
            rollout = Rollout(path)

            def append(*events):
                with path.open('a', encoding='utf-8') as log:
                    for entry in events:
                        log.write(json.dumps(entry) + '\n')
                return rollout.read()

            history = append(event(100, {'type': 'task_started', 'turn_id': 'turn'}),
                             context(101, 'turn', 'gpt-6.2-sol', 'medium'),
                             message(110, report(percent=40)))
            self.assertEqual(history.display_model_label, 'Sol 6.2 Medium')
            self.assertEqual(append(selection(120, 'gpt-6-astra', 'high')).display_model_label,
                             'Astra High (next turn)')
            self.assertEqual(append(selection(130, 'gpt-6-astra', 'xhigh')).display_model_label,
                             'Astra Extra High (next turn)')
            self.assertEqual(append(selection(140, 'gpt-6-astra', [])).display_model_label,
                             'Astra Extra High (next turn)')
            self.assertEqual(history.model_label, 'Sol 6.2 Medium')
            self.assertEqual(history.last_report, 110)
            self.assertEqual(history.tasks['T1'].percent, 40)

            history = append(event(150, {'type': 'task_complete', 'turn_id': 'turn'}),
                             event(160, {'type': 'task_started', 'turn_id': 'next',
                                         'turn_attribution': {'turn_trigger': 'goal'}}))
            self.assertEqual(history.display_model_label, 'Astra Extra High')
            history = append(context(161, 'next', 'gpt-6-astra', 'xhigh'))
            self.assertEqual(history.display_model_label, 'Astra Extra High')
            self.assertEqual(history.last_report, 110)
            self.assertEqual(history.tasks['T1'].percent, 40)

    def test_fast_selection_refreshes_without_a_new_report(self):
        history = self.history
        context = {'model': 'gpt-6.2-sol', 'effort': 'medium'}

        def select(timestamp, tier):
            history.record(event(timestamp, {'type': 'thread_settings_applied',
                                             'thread_settings': {'model': 'gpt-6.2-sol',
                                                                 'reasoning_effort': 'medium',
                                                                 'service_tier': tier}}))

        history.record(event(120, context, 'turn_context'))
        self.assertEqual(history.display_model_label, 'Sol 6.2 Medium')
        select(121, 'default')
        select(130, 'priority')
        self.assertEqual(history.display_model_label, 'Sol 6.2 Medium · Fast (next turn)')

        history.record(event(140, {'type': 'task_complete', 'turn_id': 'turn'}))
        history.record(event(150, {'type': 'task_started', 'turn_id': 'next'}))
        history.record(event(151, context, 'turn_context'))
        self.assertEqual(history.display_model_label, 'Sol 6.2 Medium · Fast')
        select(160, 'fast')
        self.assertEqual(history.display_model_label, 'Sol 6.2 Medium · Fast')
        select(165, None)
        self.assertEqual(history.display_model_label, 'Sol 6.2 Medium (next turn)')
        self.assertIsNone(history.last_report)

        history.record(event(170, {'type': 'task_complete', 'turn_id': 'next'}))
        history.record(event(180, {'type': 'task_started', 'turn_id': 'final'}))
        history.record(event(181, {**context, 'service_tier': 'priority'}, 'turn_context'))
        self.assertEqual(history.display_model_label, 'Sol 6.2 Medium · Fast')
        history.record(event(182, {**context, 'service_tier': 'default'}, 'turn_context'))
        self.assertEqual(history.display_model_label, 'Sol 6.2 Medium')

    def test_cutoff_and_renamed_task(self):
        self.history.record(message(150, report(percent=40)))
        self.history.record(message(200, report(1, title='Renamed', percent=45)))
        self.assertEqual(self.history.baseline(1099)['T1'].title, 'Test')
        self.assertEqual(self.history.baseline(1099)['T1'].milestone, 0)
        self.assertEqual(self.history.baseline(1100)['T1'].milestone, 1)
        self.assertEqual(self.history.baseline(1009), {})

    def test_current_heading_ages_and_resets_on_identical_report(self):
        self.assertEqual(self.history.current_heading(289.9), 'Now')
        self.assertEqual(self.history.current_heading(290), '-3min')
        self.assertEqual(self.history.current_heading(350), '-4min')
        self.history.record(message(350, report()))
        self.assertEqual(len(self.history.snapshots), 1)
        self.assertEqual(self.history.current_heading(350), 'Now')

    def test_routine_status_update_does_not_delay_check(self):
        self.history.record(message(500, report(notes='Still trying')))
        self.history.record(message(900, report(notes='Still trying')))
        self.assertEqual(len(self.history.snapshots), 2)
        self.assertEqual(self.history.due(1009), [])
        self.assertEqual(self.history.due(1010), ['T1'])

    def test_check_replay_ack_and_completion(self):
        check = 'a' * 32
        self.history.record(message(1010, f'[Codex Progress check-in {check}: T1] Assess', 'user'))
        self.assertEqual(self.history.due(1020), [])
        self.history.record(message(1021, report(assessment='Trouble', check=check)))
        self.assertEqual(self.history.pending, {})
        self.assertEqual(self.history.due(1921), ['T1'])
        self.history.record(event(1930, {'type': 'task_complete', 'turn_id': 'turn'}))
        self.assertEqual(self.history.due(3000), [])

    def test_actionable_alerts_stop_check_timer(self):
        for assessment in ('Issue', 'Needs input'):
            self.history.record(message(200, report(assessment=assessment)))
            self.assertEqual(self.history.due(1200), [])

    def test_subtask_ids_survive_check_in_replay(self):
        ids = ['T3', 'T3a', 'T3a1', 'T3b', 'T4']
        titles = ['Step 3', '↳ First substep', '  ↳ Nested substep', '↳ Second substep', 'Step 4']
        rows = [report(title=title).splitlines()[1].replace('T1 |', f'{key} |', 1)
                for key, title in zip(ids, titles)]
        checklist = '\n'.join(['**Task progress**', *rows])
        self.history.record(message(200, checklist))
        self.assertEqual(list(self.history.tasks), ids)
        self.assertEqual([task.title for task in self.history.tasks.values()], titles)
        self.assertEqual(self.history.due(1100), ids)

        check = 'b' * 32
        marker = f'[Codex Progress check-in {check}: T3, T3a, T3a1] Assess'
        self.history.record(message(1100, marker, 'user'))
        self.assertEqual(self.history.pending, dict.fromkeys(ids[:3], check))
        reply = checklist.replace('**Task progress**', f'**Task progress**\nCheck-in: {check}')
        self.history.record(message(1101, reply))
        self.assertEqual(self.history.pending, {})
        self.assertEqual(self.history.due(1101), ids[3:])

    def test_issue_freezes_clock_only_during_whole_session_wait(self):
        issue = report(assessment='Issue', status='Blocked')
        independent = '\n- [ ] T2 | Verify fixture | In progress | 35% | 0 | Normal | — | — | Running tests'
        self.history.record(message(200, issue + independent))
        self.assertEqual(self.history.clock.total(250), 150)
        token = 'a' * 32
        self.history.record(message(250, issue + '\n\nPolicy applied: ' + token))
        self.assertEqual(self.history.policy_ack, token)
        self.assertEqual(self.history.clock.total(300), 150)
        self.history.record(message(310, report()))
        self.assertEqual(self.history.clock.total(340), 180)

    def test_small_gains_accumulate_and_downward_corrections_are_immediate(self):
        self.history.record(message(200, report(percent=40)))
        self.history.record(message(900, report(1, percent=42)))
        self.assertEqual(self.history.tasks['T1'].progress_text, '40%')
        self.assertEqual(self.history.due(1010), ['T1'])
        self.history.record(message(1011, report(1, percent=45)))
        self.assertTrue(self.history.tasks['T1'].advanced_since(self.history.baseline(1100)['T1']))
        self.assertEqual(self.history.due(1910), [])
        self.history.record(message(1900, report(1, percent=43)))
        self.assertEqual(self.history.tasks['T1'].progress_text, '43%')
        self.assertEqual(self.history.due(1911), ['T1'])

    def test_confirmed_completion_under_five_points(self):
        self.history.record(message(200, report(percent=98)))
        self.history.record(message(300, report(1, percent=100, status='Done')))
        self.assertTrue(self.history.tasks['T1'].advanced_since(self.history.baseline(1110)['T1']))

    def test_second_confirmed_stall_escalates_and_question_takes_priority(self):
        def reply(sent, token, assessment):
            self.history.record(message(sent, f'[Codex Progress check-in {token}: T1] Assess', 'user'))
            self.history.record(message(sent + 1, report(assessment=assessment, check=token)))
        token = '1' * 32
        reply(1010, token, 'Trouble')
        self.assertEqual(self.history.attention_tasks(), ())
        self.history.record(message(1012, report(assessment='Trouble', check=token)))
        self.assertEqual(self.history.stall_checks, {'T1': 1})
        reply(1911, '2' * 32, 'Normal')
        self.assertEqual(self.history.due(2812), ['T1'])
        reply(2812, '3' * 32, 'Trouble')
        self.assertEqual(self.history.tasks['T1'].assessment, 'Trouble')
        reply(3713, '4' * 32, 'Trouble')
        self.assertEqual(self.history.tasks['T1'].assessment, 'Issue')
        self.assertEqual(self.history.attention_tasks(), (self.history.tasks['T1'],))
        self.assertEqual(self.history.due(5000), [])
        self.history.record(message(3800, report(assessment='Needs input', status='Blocked')))
        self.assertEqual(self.history.tasks['T1'].assessment, 'Needs input')

    def test_attention_order_and_resolution(self):
        issue = report(assessment='Issue', status='Blocked', notes='Cannot sign packages')
        question = '\n- [ ] T2 | Rollout | Blocked | 40% | 0 | Needs input | — | — | Staging only?'
        second = '\n- [ ] T3 | Tests | Blocked | 30% | 0 | Issue | — | — | Runner unavailable'
        self.history.record(message(200, issue + question + second))
        self.assertEqual([task.id for task in self.history.attention_tasks()], ['T2', 'T1', 'T3'])
        self.assertEqual(self.history.attention_tasks()[0].work, 'Staging only?')
        self.history.record(message(210, issue + second))
        self.assertEqual([task.id for task in self.history.attention_tasks()], ['T1', 'T3'])
        self.history.record(message(220, report(1, status='Done', percent=100)))
        self.history.record(event(230, {'type': 'task_complete', 'turn_id': 'turn'}))
        self.assertEqual(self.history.attention_tasks(), ())
        self.assertTrue(self.history.result()[1])

    def test_attention_persists_within_goal_and_clears_for_planning_and_new_work(self):
        goal = {'status': 'active', 'createdAt': 120, 'objective': 'Test'}
        self.history.record(event(120, {'type': 'thread_goal_updated', 'goal': goal}))
        self.history.record(message(130, report(assessment='Issue', status='Blocked')))
        self.history.record(event(140, {'type': 'task_complete', 'turn_id': 'turn'}))
        self.history.record(event(150, {'type': 'task_started', 'turn_id': 'next',
                                        'turn_attribution': {'turn_trigger': 'goal'}}))
        self.assertEqual([task.id for task in self.history.attention_tasks()], ['T1'])
        self.history.record(event(160, {'type': 'task_complete', 'turn_id': 'next'}))
        self.history.record(event(170, {'type': 'task_started', 'turn_id': 'plan',
                                        'collaboration_mode_kind': 'plan'}))
        self.assertEqual(self.history.attention_tasks(), ())
        self.history.record(event(180, {'type': 'thread_goal_updated', 'goal': {**goal, 'status': 'paused'}}))
        self.history.record(event(190, {'type': 'task_started', 'turn_id': 'new'}))
        self.assertEqual(self.history.attention_tasks(), ())

    def test_questions_pause_rows_until_the_user_authorizes_work(self):
        question = report(assessment='Needs input', status='Blocked')
        paused = '\n- [ ] T2 | Verify fixture | Blocked | 35% | 0 | Normal | Fixture audit (Waiting) | — | Waiting for a decision'
        self.history.record(message(400, question + paused))
        self.assertEqual(self.history.due(1500), [])
        authorized = paused.replace('Blocked', 'In progress').replace('(Waiting)', '(On it)')
        self.history.record(message(1501, question + authorized))
        self.assertEqual(self.history.due(2401), ['T2'])

    def test_plan_turn_accepts_requested_reports_without_check_ins(self):
        self.history.record(event(120, {'type': 'task_complete', 'turn_id': 'turn'}))
        self.history.record(event(200, {'type': 'task_started', 'turn_id': 'planning',
                                        'collaboration_mode_kind': 'plan'}))
        self.history.record(message(205, 'I am comparing the options.'))
        self.assertFalse(self.history.report_view.tracked)
        self.history.record(message(210, 'Show progress in the viewer while you plan.', 'user'))
        self.history.record(message(220, report(1, title='Planning', percent=40)))
        self.assertTrue(self.history.plan_mode)
        self.assertTrue(self.history.report_view.tracked)
        self.assertEqual(self.history.report_view.tasks['T1'].percent, 40)
        self.assertEqual(self.history.tasks['T1'].title, 'Test')
        self.assertEqual(self.history.due(2000), [])
        self.history.record(message(230, report(2, title='Planning', percent=70)))
        self.history.record(event(240, {'type': 'task_complete', 'turn_id': 'planning'}))
        self.assertEqual(self.history.report_view.tasks['T1'].percent, 70)
        self.assertIsNone(self.history.result())
        self.history.record(event(250, {'type': 'task_started', 'turn_id': 'other-plan',
                                        'collaboration_mode_kind': 'plan'}))
        self.history.record(message(260, 'Another planning question.'))
        self.assertFalse(self.history.report_view.tracked)
        self.history.record(event(2100, {'type': 'task_started', 'turn_id': 'execution',
                                         'collaboration_mode_kind': 'default'}))
        self.history.record(message(2110, report(1, title='Execution')))
        self.assertFalse(self.history.plan_mode)
        self.assertIs(self.history.report_view, self.history)
        self.assertEqual(self.history.tasks['T1'].title, 'Execution')

    def test_goal_continuation_preserves_milestone_clock(self):
        history = History()
        goal = {'status': 'active', 'createdAt': 50, 'objective': 'Test'}
        history.record(event(50, {'type': 'thread_goal_updated', 'goal': goal}))
        history.record(event(100, {'type': 'task_started', 'turn_id': 'first'}))
        history.record(message(110, report()))
        history.record(event(700, {'type': 'task_complete', 'turn_id': 'first'}))
        self.assertEqual(history.due(1100), [])
        history.record(event(800, {'type': 'task_started', 'turn_id': 'next',
                                   'turn_attribution': {'turn_trigger': 'goal'}}))
        history.record(message(1000, report(notes='Still running')))
        self.assertEqual(history.due(1009), [])
        self.assertEqual(history.due(1010), ['T1'])
        history.record(event(1020, {'type': 'thread_goal_updated',
                                    'goal': {**goal, 'status': 'paused'}}))
        self.assertEqual(history.due(2000), [])

    def test_result_uses_final_message_and_clears_for_new_work(self):
        final = message(150, 'Verified that legacy configs now load.\nAll tests passed.\nExtra detail.\n\n'
                        + report(1, percent=100, status='Done'))
        final['payload']['phase'] = 'final_answer'
        self.history.record(final)
        self.history.record(event(160, {'type': 'task_complete', 'turn_id': 'turn'}))
        self.assertEqual(self.history.result(), (160, True, 'Verified that legacy configs now load.\nAll tests passed.'))
        self.history.record(event(170, {'type': 'task_started', 'turn_id': 'new'}))
        self.assertIsNone(self.history.result())
        self.assertFalse(self.history.tasks)

    def test_incomplete_and_interrupted_jobs_never_show_done(self):
        self.history.record(event(150, {'type': 'task_complete', 'turn_id': 'turn'}))
        self.assertEqual(self.history.result(), (150, False, 'Test · Working'))
        self.assertEqual(self.history.stop_reason(), 'Work remains unfinished')
        self.history.record(event(160, {'type': 'task_started', 'turn_id': 'next'}))
        self.history.record(message(170, report(1, status='Done', percent=100)))
        self.history.record(event(180, {'type': 'turn_aborted', 'turn_id': 'next'}))
        self.assertEqual(self.history.result(), (180, False, 'Confirmed result'))
        self.assertEqual(self.history.stop_reason(), 'Run interrupted')

    def test_failed_result_uses_final_explanation(self):
        self.history.record(event(150, {'type': 'task_failed', 'turn_id': 'turn',
                                        'last_agent_message': 'The test runner exited unexpectedly.'}))
        self.assertEqual(self.history.result(), (150, False, 'The test runner exited unexpectedly.'))
        self.assertEqual(self.history.stop_reason(), 'Run failed')

    def test_goal_result_waits_for_explicit_completion(self):
        self.history.record(event(120, {'type': 'thread_goal_updated',
                                        'goal': {'status': 'active', 'createdAt': 120,
                                                 'objective': 'Check compatibility'}}))
        self.history.record(message(130, report(1, percent=100, status='Done')))
        self.history.record(event(140, {'type': 'task_complete', 'turn_id': 'turn'}))
        self.assertIsNone(self.history.result('active'))
        self.assertEqual(self.history.result('complete'), (140, True, 'Confirmed result'))
        self.assertEqual(self.history.result('paused'), (140, False, 'Confirmed result'))
        self.history.goal_status = 'paused'
        self.assertEqual(self.history.stop_reason(), 'Goal paused')

    def test_execution_clock_subtracts_overlapping_waits_and_freezes(self):
        history = self.history
        self.assertEqual(history.clock.total(130), 30)
        history.record(event(140, {'type': 'function_call', 'name': 'request_user_input',
                                   'call_id': 'question'}, 'response_item'))
        history.clock.wait('daemon', True, 141)
        self.assertEqual(history.clock.total(190), 40)
        history.record(event(200, {'type': 'function_call_output',
                                   'call_id': 'question'}, 'response_item'))
        history.clock.wait('daemon', False, 202)
        history.clock.wait('daemon', True, 210)
        history.clock.wait('daemon', False, 240)
        history.record(event(250, {'type': 'task_complete', 'turn_id': 'turn'}))
        self.assertEqual(history.clock.total(900), 58)
        history.record(event(910, {'type': 'task_started', 'turn_id': 'next'}))
        self.assertEqual(history.clock.total(920), 10)

    def test_execution_clock_keeps_goal_turns_and_excludes_pauses(self):
        history = self.history
        goal = {'createdAt': 110, 'objective': 'Check compatibility'}
        def update_goal(when, status):
            history.record(event(when, {'type': 'thread_goal_updated',
                                        'goal': {**goal, 'status': status}}))
        update_goal(110, 'active')
        update_goal(140, 'paused')
        update_goal(200, 'active')
        history.record(event(220, {'type': 'task_complete', 'turn_id': 'turn'}))
        self.assertEqual(history.clock.total(600), 60)
        history.record(event(610, {'type': 'task_started', 'turn_id': 'next',
                                   'turn_attribution': {'turn_trigger': 'goal'}}))
        history.record(message(640, report(assessment='Needs input', status='Blocked')))
        self.assertEqual(history.clock.total(690), 90)
        history.record(event(700, {'type': 'task_complete', 'turn_id': 'next'}))
        self.assertEqual(history.clock.total(900), 90)

    def test_replay_does_not_carry_an_old_goal_into_a_new_job(self):
        goal = {'createdAt': 100, 'objective': 'Old work', 'status': 'active'}
        records = [
            event(100, {'type': 'thread_goal_updated', 'goal': goal}),
            event(101, {'type': 'task_started', 'turn_id': 'old',
                        'turn_attribution': {'turn_trigger': 'goal'}}),
            event(19000, {'type': 'task_complete', 'turn_id': 'old'}),
            event(20000, {'type': 'task_started', 'turn_id': 'new',
                          'turn_attribution': {'turn_trigger': 'user'}}),
        ]
        complete = GoalSnapshot.from_metadata({**goal, 'status': 'complete', 'updatedAt': 19000})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'session.jsonl'
            path.write_text(''.join(json.dumps(record) + '\n' for record in records))
            existing = Rollout(path)
            existing.set_goal(GoalSnapshot.from_metadata(goal))
            self.assertGreater(existing.read().clock.total(20720), 720)
            reopened = Rollout(path)
            for reader in (existing, reopened):
                reader.set_goal(complete)
                result = reader.read()
                self.assertFalse(result.job_is_goal)
                self.assertEqual(result.clock.total(20720), 720)
            self.assertEqual(Rollout(path).read().clock.total(20720), 720)

    def test_confirmed_goal_keeps_time_across_ordinary_and_automatic_turns(self):
        goal = {'createdAt': 100, 'objective': 'Current goal', 'status': 'active'}
        history = History(goal_snapshot=GoalSnapshot.from_metadata(goal))
        history.record(event(100, {'type': 'thread_goal_updated', 'goal': goal}))
        history.record(event(110, {'type': 'task_started', 'turn_id': 'first'}))
        history.record(event(210, {'type': 'task_complete', 'turn_id': 'first'}))
        history.record(event(400, {'type': 'task_started', 'turn_id': 'next',
                                   'turn_attribution': {'turn_trigger': 'goal'}}))
        self.assertEqual(history.clock.total(450), 150)

    def test_positive_milestone_needs_evidence(self):
        self.assertIsNone(parse_report(report(1).replace('Confirmed result', '—')))

    def test_invisible_character_in_percentage_and_rejection_reason(self):
        complete = report(1, percent=100, status='Done')
        self.history.record(message(120, complete.replace('100%', '1\u200c00%')))
        self.assertEqual(self.history.tasks['T1'].percent, 100)
        self.history.record(message(130, complete.replace('100%', '101%')))
        self.assertEqual(self.history.last_report, 120)
        self.assertEqual(self.history.report_rejection, (130, 'invalid progress percentage'))
        self.history.record(message(140, complete))
        self.assertIsNone(self.history.report_rejection)

    def test_incremental_read_defers_large_replays_and_catches_up(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'session.jsonl'
            start = event(100, {'type': 'task_started', 'turn_id': 'turn'})
            padding = event(105, {'type': 'unused', 'padding': 'x' * 1024})
            events = [start] + [padding] * 2048 + [message(110, report(percent=40))]
            path.write_text(''.join(json.dumps(entry) + '\n' for entry in events))
            rollout = Rollout(path)
            self.assertIsNone(rollout.read(incremental_only=True))
            self.assertEqual(rollout.offset, 0)
            self.assertEqual(rollout.read().tasks['T1'].percent, 40)
            with path.open('a') as log:
                log.write(json.dumps(message(120, report(1, percent=60))) + '\n')
            self.assertEqual(rollout.read(incremental_only=True).tasks['T1'].percent, 60)
            replacement = path.with_suffix('.new')
            replacement.write_text(json.dumps(start) + '\n')
            replacement.replace(path)
            self.assertIsNone(rollout.read(incremental_only=True))
            self.assertFalse(rollout.read().tracked)

    def test_substeps_keep_title_indentation_and_report_order(self):
        titles = ['Step 1', '↳ Substep 1', '  ↳ Sub-substep 1', '  ↳ Sub-substep 2',
                  '↳ Substep 2', 'Step 2']
        rows = [report(title=title, percent=40).splitlines()[1].replace('T1 |', f'T{i} |', 1)
                for i, title in enumerate(titles, 1)]
        tasks, _ = parse_report('\n'.join(['**Task progress**', *rows]))
        self.assertEqual([task.title for task in tasks.values()], titles)

    def test_percent_estimates_and_legacy_reports(self):
        self.assertEqual(self.history.tasks['T1'].progress_text, '?')
        estimated = report().replace('In progress | 0', 'In progress | 45% | 0')
        self.history.record(message(200, estimated))
        task = self.history.tasks['T1']
        self.assertEqual(task.progress_text, '45%')
        self.assertFalse(task.advanced_since(self.history.baseline(1070)['T1']))
        self.assertIsNone(parse_report(estimated.replace('45%', '101%')))

    def test_demo_has_visible_delta_and_active_agent_count(self):
        history = example(1000)
        self.assertEqual(history.attention_tasks(), ())
        before = history.baseline(1000)
        self.assertEqual(before['T1'].progress_text, '35%')
        self.assertEqual(history.tasks['T1'].progress_text, '100%')
        self.assertTrue(history.tasks['T1'].advanced_since(before['T1']))
        self.assertEqual(history.tasks['T1'].subagents_on_it, 0)
        self.assertEqual(history.tasks['T2'].subagents_on_it, 2)
        self.assertEqual(history.tasks['T5'].progress_text, '-')

    def test_assignment_change_does_not_count_as_progress(self):
        self.history.record(message(200, report().replace('Agent (On it)', 'Agent (Returned)')))
        self.assertEqual(self.history.tasks['T1'].milestone, 0)
        self.assertEqual(self.history.tasks['T1'].agents, 'Agent (Returned)')
        self.assertEqual(self.history.due(1010), ['T1'])

    def test_agent_count_accepts_active_assignments_with_or_without_parentheses(self):
        roster = 'Config audit On it, Fixture audit (On it), CI audit Waiting, Package audit (Returned)'
        self.history.record(message(200, report().replace('Agent (On it)', roster)))
        self.assertEqual(self.history.tasks['T1'].subagents_on_it, 2)

        updated = roster.replace('Config audit On it', 'Config audit Returned')
        self.history.record(message(210, report().replace('Agent (On it)', updated)))
        self.assertEqual(self.history.tasks['T1'].subagents_on_it, 1)

    def test_partial_and_malformed_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'rollout.jsonl'
            valid = json.dumps(message(100, report())).encode()
            path.write_bytes(valid)
            rollout = Rollout(path)
            self.assertFalse(rollout.read().tasks)
            with path.open('ab') as log:
                log.write(b'\ninvalid JSON\n')
            self.assertEqual(rollout.read().tasks['T1'].title, 'Test')
            self.assertEqual(Rollout(path).read().tasks, rollout.read().tasks)
