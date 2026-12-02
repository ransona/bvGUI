function reply = rasterStimulusRequest(params, action, cancelled)
%RASTERSTIMULUSREQUEST Separate opto_raster client; no opto_2p/SLM commands.
if nargin < 3, cancelled=@()false; end
% Transport and timeout are machine-level settings, not feature properties.
host=getenv('BVG_RASTER_HOST'); if isempty(host), host='158.109.214.227'; end
portValue=getenv('BVG_RASTER_PORT'); if isempty(portValue), portValue='8888'; end
port=str2double(portValue);
timeoutValue=getenv('BVG_RASTER_TRIGGER_TIMEOUT_S');
if isempty(timeoutValue), timeoutValue='30'; end
triggerTimeout=str2double(timeoutValue);
persistent durations
if isempty(durations), durations=containers.Map('KeyType','char','ValueType','double'); end
assert(~isfield(params,'duration'),'Remove duration from opto_raster; it belongs to the schema pattern.');
common=any(strcmpi(strtrim(char(params.common_schema)),{'1','true'}));
assert(any(strcmpi(strtrim(char(params.common_schema)),{'0','1','true','false'})), ...
    'common_schema must be 0/1 or true/false.');
mouse=''; if isfield(params,'mouse_id'), mouse=char(params.mouse_id); end
assert(common || ~isempty(mouse),'Mouse-specific raster schema requires the experiment mouse ID.');
identity=sprintf('%s:%d/%s/%s/%s/%d',host,port,mouse,params.schema_name,params.pattern_name,common);
assert(~isempty(host) && isfinite(port) && port>=1 && port<=65535 && port==round(port), ...
    'Configure the raster endpoint in the bvGUI machine settings.');
switch action
    case 'start'
        request=struct('action','raster_stimulus', ...
            'request_id',char(java.util.UUID.randomUUID()), ...
            'schema_name',char(params.schema_name),'pattern_name',char(params.pattern_name), ...
            'mouse_id',mouse,'common_schema',common);
        reply=sendRequest(request,60);
        assert(strcmp(reply.status,'ready') && strcmp(reply.request_id,request.request_id), ...
            'Raster preparation failed: %s',jsonencode(reply));
        assert(isfield(reply,'duration_s') && isfinite(reply.duration_s) && reply.duration_s>0, ...
            'Raster server did not return the schema pattern duration.');
        durations(identity)=reply.duration_s;
    case 'wait'
        assert(isKey(durations,identity),'Start the raster pattern before waiting for completion.');
        duration=durations(identity);
        timeout=triggerTimeout;
        assert(isfinite(timeout) && timeout>0,'trigger_timeout must be positive finite seconds.');
        deadline=tic;
        while toc(deadline)<duration+timeout+5
            drawnow limitrate;
            if cancelled()
                % User aborts are an expected cleanup path.  Stop the armed
                % Raster record and return normally so bvGUI does not show a
                % MATLAB error stack for an intentional abort.
                try
                    sendRequest(struct('action','raster_stop'),3);
                catch ME
                    warning('Raster:AbortStop','Raster stop request failed during abort: %s',ME.message);
                end
                if isKey(durations,identity), remove(durations,identity); end
                reply=struct('status','aborted');
                return;
            end
            reply=sendRequest(struct('action','raster_status'),5);
            assert(strcmp(reply.status,'ready'),'Raster status failed: %s',jsonencode(reply));
            if reply.idle
                if ~reply.raster.completed
                    warning('Raster:Incomplete','Raster output stopped before completing the record.');
                end
                if isKey(durations,identity), remove(durations,identity); end
                return;
            end
            pause(0.1);
        end
        if cancelled()
            reply=struct('status','aborted');
            return;
        end
        error('Raster did not finish; check imaging frame clocks and external TTL.');
    case 'stop'
        try
            reply=sendRequest(struct('action','raster_stop'),3);
        catch ME
            warning('Raster:Stop','Raster stop request failed: %s',ME.message);
            reply=struct('status','error');
        end
    otherwise
        error('Unknown raster client action.');
end

    function response=sendRequest(request,timeoutS)
        sock=java.net.DatagramSocket();
        cleanup=onCleanup(@()sock.close()); %#ok<NASGU>
        sock.setSoTimeout(round(timeoutS*1000));
        bytes=unicode2native(jsonencode(request),'UTF-8');
        address=java.net.InetAddress.getByName(host);
        sock.send(java.net.DatagramPacket(bytes,numel(bytes),address,port));
        packet=java.net.DatagramPacket(zeros(65535,1,'uint8'),65535);
        sock.receive(packet);
        data=typecast(packet.getData(),'uint8');
        response=jsondecode(native2unicode(data(1:packet.getLength())','UTF-8'));
    end
end
