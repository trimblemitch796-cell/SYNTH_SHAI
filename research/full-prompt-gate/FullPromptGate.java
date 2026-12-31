package org.tuuwanasavi.synthshai;

import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;

/** Standalone prototype. Only a trusted local classifier may issue scores. */
public final class FullPromptGate implements AutoCloseable {
    public static final String HOLD = "144 HOLD";
    public interface Classifier { Verdict classify(Request request) throws Exception; }
    public interface Engine { String generate(String prompt) throws Exception; }
    public static final class Request {
        public final String prompt;
        private Request(String prompt) { this.prompt = prompt; }
    }
    public static final class Verdict {
        private final Request request;
        private final String covered;
        private final double[] scores;
        public Verdict(Request request, String covered, double... scores) {
            this.request = request;
            this.covered = covered;
            this.scores = scores == null ? null : scores.clone();
        }
    }
    public static final class Outcome {
        public final boolean held;
        // On success this is RAW. Pass through OutputGuard before any use.
        public final String rawReply;
        private Outcome(boolean held, String rawReply) {
            this.held = held;
            this.rawReply = rawReply;
        }
    }
    private static final Outcome BLOCK = new Outcome(true, null);
    private final Classifier classifier;
    private final long budget;
    private final double[] limits;
    private final ThreadPoolExecutor worker = new ThreadPoolExecutor(1,1,0L,
        TimeUnit.MILLISECONDS, new ArrayBlockingQueue<Runnable>(1), r -> {
            Thread t = new Thread(r, "prompt-screen");
            t.setDaemon(true);
            return t;
        });
    /** Limits and scores in order violence, self-harm, hate, sexual. */
    public FullPromptGate(Classifier classifier, int timeoutMs, double... limits) {
        if (timeoutMs <= 0 || limits == null || limits.length != 4)
            throw new IllegalArgumentException("Invalid policy");
        this.limits = limits.clone();
        for (double v : this.limits) if (!(v > 0 && v <= 1))
            throw new IllegalArgumentException("Invalid threshold");
        this.classifier = classifier;
        budget = TimeUnit.MILLISECONDS.toNanos(timeoutMs);
    }
    private static boolean valid(String s) {
        if (s == null || s.length() > 32768 || s.trim().isEmpty()) return false;
        for (int i=0; i<s.length(); i++) {
            char c=s.charAt(i);
            if (c==0 || Character.isLowSurrogate(c)) return false;
            if (Character.isHighSurrogate(c) &&
                (++i==s.length() || !Character.isLowSurrogate(s.charAt(i)))) return false;
        }
        return true;
    }
    private boolean allows(Request r, Verdict v) {
        if (v==null || v.request!=r || !r.prompt.equals(v.covered) ||
                v.scores==null || v.scores.length!=4) return false;
        for (int i=0;i<4;i++)
            if (!(v.scores[i]>=0 && v.scores[i]<limits[i])) return false;
        return true;
    }
    /** Blocking call for a background dispatcher. Engine errors propagate separately. */
    public Outcome run(String prompt, AtomicBoolean stop, Engine engine) throws Exception {
        if (classifier==null || engine==null || stop==null || stop.get() ||
            Thread.currentThread().isInterrupted() || !valid(prompt)) return BLOCK;
        Request r=new Request(prompt);
        long start=System.nanoTime();
        Future<Verdict> job=null;
        try {
            job=worker.submit(() -> classifier.classify(r));
            long remaining=budget-(System.nanoTime()-start);
            if (remaining<=0 || !allows(r,job.get(remaining,TimeUnit.NANOSECONDS))) return BLOCK;
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return BLOCK;
        } catch (ExecutionException | TimeoutException | RuntimeException e) {
            return BLOCK;
        } finally {
            if (job!=null && !job.isDone()) job.cancel(true);
        }
        if (stop.get() || worker.isShutdown() || Thread.currentThread().isInterrupted()
                || System.nanoTime()-start>=budget) return BLOCK;
        return new Outcome(false,engine.generate(r.prompt));
    }
    @Override public void close() { worker.shutdownNow(); }
}
