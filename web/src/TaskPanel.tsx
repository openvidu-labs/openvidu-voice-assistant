import { useTextStream } from '@livekit/components-react';
import { CheckCircle2, CircleSlash, Loader2, Sparkles, XCircle } from 'lucide-react';
import { type ReactNode, useMemo } from 'react';
import { useI18n } from './i18n';

// Events the agent sends on this topic (agent/jarvis/agent.py, UI_TOPIC).
const TOPIC = 'jarvis.events';

type TaskView = {
  id: string;
  description: string;
  status: string;
  steps: string[];
  result?: string;
};

type Status = 'running' | 'completed' | 'failed' | 'cancelled';
const ICON: Record<Status, ReactNode> = {
  running: <Loader2 size={14} className="spin" />,
  completed: <CheckCircle2 size={14} />,
  failed: <XCircle size={14} />,
  cancelled: <CircleSlash size={14} />,
};

export function TaskPanel() {
  const { t } = useI18n();
  const { textStreams } = useTextStream(TOPIC);

  const tasks = useMemo(() => {
    const byId = new Map<string, TaskView>();
    for (const stream of textStreams) {
      let ev: Record<string, any>;
      try {
        ev = JSON.parse(stream.text);
      } catch {
        continue; // still arriving
      }
      if (ev.event === 'task') {
        const task: TaskView = byId.get(ev.id) ?? {
          id: ev.id,
          description: '',
          status: 'running',
          steps: [],
        };
        task.status = ev.status;
        if (ev.description) task.description = ev.description;
        if (ev.result || ev.error) task.result = ev.result || ev.error;
        byId.set(ev.id, task);
      } else if (ev.event === 'task_step') {
        const task = byId.get(ev.id);
        if (task) task.steps = [...task.steps, ev.label || ev.tool];
      }
    }
    return [...byId.values()].reverse();
  }, [textStreams]);

  return (
    <section className="card tasks">
      <h2 className="card-header">
        <span className="icon-square">
          <Sparkles size={14} />
        </span>
        {t.tasks}
      </h2>
      {tasks.length === 0 && (
        <p className="empty">{t.tasksEmpty}</p>
      )}
      {tasks.map((task) => {
        const status = (task.status in ICON ? task.status : 'running') as Status;
        return (
          <article key={task.id} className={`task ${task.status}`}>
            <span className="task-status">
              {ICON[status]} {t.taskStatus[status]}
            </span>
            <p className="task-desc" title={task.description}>
              {task.description}
            </p>
            {task.steps.length > 0 && (
              <ol className="task-steps">
                {task.steps.slice(-5).map((step, i, shown) => (
                  <li
                    key={i}
                    className={i === shown.length - 1 && task.status === 'running' ? 'current' : ''}
                  >
                    {step}
                  </li>
                ))}
              </ol>
            )}
            {task.result && task.status !== 'running' && (
              <p className="task-result">{task.result}</p>
            )}
          </article>
        );
      })}
    </section>
  );
}
