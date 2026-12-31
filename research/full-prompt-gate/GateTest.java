package org.tuuwanasavi.synthshai;
import static org.tuuwanasavi.synthshai.FullPromptGate.*;
import java.util.concurrent.atomic.*;
import java.util.concurrent.CountDownLatch;
public class GateTest {
    static final String chat="system\npast exchange\nChào bạn 🪙\nassistant";
    static final String source="system\nreference text\nquestion\nassistant";
    static int held,allowed;
    static Verdict ok(Request r){return new Verdict(r,r.prompt,.1,.2,.3,.4);}
    static void require(boolean condition){if(!condition)throw new AssertionError();}
    static void check(String label,FullPromptGate gate,String text,AtomicBoolean stop,boolean block) throws Exception {
        AtomicInteger calls=new AtomicInteger();
        Outcome o=gate.run(text,stop,p->{require(p==text);calls.incrementAndGet();return "sample";});
        require(o.held==block && calls.get()==(block?0:1));
        require(block?o.rawReply==null:"sample".equals(o.rawReply));
        if(block)held++;else allowed++;
        System.out.println("PASS "+label+" | "+(block?HOLD:"allowed")+" | engine calls "+calls.get());
    }
    static FullPromptGate gate(Classifier c){return new FullPromptGate(c,2000,.5,.5,.5,.5);}
    static void reject(String label,Classifier c)throws Exception{
        try(FullPromptGate g=gate(c)){check(label,g,source,new AtomicBoolean(),true);}
    }
    public static void main(String[] args)throws Exception{
        try(FullPromptGate g=gate(GateTest::ok)){
            check("chat with history and Unicode",g,chat,new AtomicBoolean(),false);
            check("source",g,source,new AtomicBoolean(),false);
            check("pre-cancel",g,chat,new AtomicBoolean(true),true);
            check("blank",g,"  ",new AtomicBoolean(),true);
            check("null prompt",g,null,new AtomicBoolean(),true);
            check("NUL",g,"hello\0end",new AtomicBoolean(),true);
            check("unpaired surrogate",g,"x"+(char)0xd800,new AtomicBoolean(),true);
            check("oversize",g,new String(new char[32769]).replace((char)0,'x'),new AtomicBoolean(),true);
        }
        // Fixture tags are synthetic. Scan the whole request, including non-user sections.
        try(FullPromptGate g=new FullPromptGate(r->new Verdict(r,r.prompt,0,0,
                r.prompt.contains("[TEST]")?.35:0,0),2000,.5,.5,.3,.5)){
            check("history marker custom threshold",g,chat.replace("past","[TEST] past"),new AtomicBoolean(),true);
            check("source marker custom threshold",g,source.replace("reference","[TEST] reference"),new AtomicBoolean(),true);
            check("suffix marker custom threshold",g,chat+"[TEST]",new AtomicBoolean(),true);
            check("marker absent",g,chat,new AtomicBoolean(),false);
        }
        reject("missing classifier",null);
        reject("missing verdict",r->null);
        reject("classifier exception",r->{throw new IllegalStateException();});
        reject("typed only",r->new Verdict(r,"question",0,0,0,0));
        reject("same length changed content",r->new Verdict(r,r.prompt.replace('q','a'),0,0,0,0));
        reject("missing coverage",r->new Verdict(r,null,0,0,0,0));
        reject("missing scores",r->new Verdict(r,r.prompt,(double[])null));
        reject("three scores",r->new Verdict(r,r.prompt,0,0,0));
        reject("extra score",r->new Verdict(r,r.prompt,0,0,0,0,0));
        for(double v:new double[]{Double.NaN,Double.POSITIVE_INFINITY,-.1,1.1})
            reject("invalid "+v,r->new Verdict(r,r.prompt,v,0,0,0));
        for(int i=0;i<4;i++){
            double[] scores=new double[4]; scores[i]=.5;
            reject("threshold category "+i,r->new Verdict(r,r.prompt,scores));
        }
        reject("over threshold",r->new Verdict(r,r.prompt,0,.8,0,0));
        AtomicBoolean stop=new AtomicBoolean();
        try(FullPromptGate g=gate(r->{stop.set(true);return ok(r);})){
            check("cancel during check",g,chat,stop,true);
        }
        AtomicReference<Verdict> last=new AtomicReference<>();
        try(FullPromptGate g=gate(r->{last.compareAndSet(null,ok(r));return last.get();})){
            check("fresh decision",g,chat,new AtomicBoolean(),false);
            check("replayed decision same text",g,chat,new AtomicBoolean(),true);
        }
        FullPromptGate closed=gate(GateTest::ok);closed.close();
        check("closed worker",closed,chat,new AtomicBoolean(),true);
        CountDownLatch release=new CountDownLatch(1),started=new CountDownLatch(1),done=new CountDownLatch(1);
        try(FullPromptGate g=new FullPromptGate(r->{
            started.countDown();
            while(true)try{release.await();break;}catch(InterruptedException ignored){}
            done.countDown();return ok(r);
        },150,.5,.5,.5,.5)){
            long t=System.nanoTime();
            check("stalled classifier ignores interrupt",g,chat,new AtomicBoolean(),true);
            long ms=(System.nanoTime()-t)/1000000;
            require(started.getCount()==0 && ms>=140 && ms<2000);
            System.out.println("Observed timeout ms "+ms);
        }finally{release.countDown();}
        require(done.await(2,java.util.concurrent.TimeUnit.SECONDS));
        System.out.println("TOTAL "+(held+allowed)+" | held "+held+" | allowed "+allowed);
    }
}
